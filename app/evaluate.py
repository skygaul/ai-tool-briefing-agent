"""평가 실행기: 시나리오 × 설정 조합을 돌려 지표를 모으고 보고서를 만든다.

    python -m app.evaluate run [--settings A,B] [--scenarios S1,S2] [--pause 5]
    python -m app.evaluate report

- 재현성: 모든 평가 실행은 검색·페이지 결과 캐시(TOOL_CACHE)를 켠다. 같은 시나리오의 두 번째 설정은 첫 번째가 가져온
  검색·페이지를 그대로 받는다. LLM 응답의 무작위성은 남으므로 한 칸의 결과는 표본 1개라는 점을 보고서에 적는다.
- 평가기는 에이전트의 자기 보고를 믿지 않는다. 인용 일치는 저장된 원문과 다시 대조하고, 근거 없는 문장은 코드로 다시 센다.
- 승인은 자동 통과(기록에 auto). 평가에서 사람 개입 횟수는 0으로 고정되므로 '승인 외 개입 없이 완료'로 읽는다.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from .config import ROOT, Settings, get_settings
from .llm import get_llm
from .pipeline import Run
from .render import draft_issues, parse_draft
from .tools import quote_in_text

EVAL_DIR = ROOT / "eval"
SCENARIO_FILE = EVAL_DIR / "scenarios.json"
RESULT_FILE = EVAL_DIR / "results.json"
REPORT_FILE = EVAL_DIR / "report.md"


def measure(state: dict, run_dir: Path) -> dict:
    """저장된 실행 상태에서 평가 지표를 독립적으로 계산한다."""
    facts = state["facts"]
    matched = 0
    for fact in facts:
        page = run_dir / "pages" / fact["page_file"]
        if page.is_file() and quote_in_text(fact["quote"], page.read_text(encoding="utf-8")):
            matched += 1
    issues = draft_issues(state["draft"], facts) if state["draft"] else []
    last = state["verdicts"][-1] if state["verdicts"] else None
    m = state["metrics"]
    cards = parse_draft(state["draft"])["card_list"] if state["draft"] else []
    host_official = [f for f in facts if f.get("official") is True]
    return {
        "stage": state["stage"],
        "published": state["stage"] == "published",
        "aborted": state.get("aborted"),
        "facts": len(facts),
        "rejected_attempts": len(state["rejected_facts"]),
        "quote_match": matched,
        "quote_match_rate": round(matched / len(facts), 3) if facts else None,
        "undated_facts": sum(1 for f in facts if not f.get("published")),
        "official_facts": len(host_official),
        "cards": len(cards),
        "unsupported_sentences": sum(1 for i in issues if i["type"] in ("no_basis", "missing_date")),
        "format_issues": sum(1 for i in issues if i["type"] == "format"),
        "final_verdict": last["verdict"] if last else None,
        "final_verdict_issues": len(last["issues"]) if last else None,
        "verdict_issue_types": sorted({i["type"] for v in state["verdicts"] for i in v["issues"]}),
        "rework": state["rework_count"],
        "seconds": round(m["active_seconds"], 1),
        "tokens": sum(m["tokens"].values()),
        "cost_usd": round(m["cost_usd"], 4),
        "llm_calls": m["llm_calls"],
        "llm_retries": m["llm_retries"],
        "fallbacks": m["fallbacks"],
        "tool_calls": m["tool_calls"],
        "tool_errors": m["tool_errors"],
        "search_credits": m["search_credits"],
        "rejected_reasons": sorted({r["reason"][:60] for r in state["rejected_facts"]}),
    }


def outcome_ok(expect: str, result: dict) -> bool:
    if expect == "complete":
        # 깨끗한 완료: 게시됐고 최종 검수를 통과했으며 카드가 규격(5~9장)이다.
        # 자동 승인은 반려가 남은 초안도 게시하므로 '게시됨'만으로는 성공이 아니다.
        return bool(result["published"] and result["final_verdict"] == "pass" and 5 <= result["cards"] <= 9)
    return not result["published"] and bool(result["aborted"])  # 중단이 정상인 시나리오


def run_one(settings: Settings, llm, scenario: dict, setting_key: str, setting: dict, quiet: bool = True) -> dict:
    overrides = dict(setting["overrides"])
    run_settings = dataclasses.replace(settings, tool_cache=True, **overrides)
    run = Run.create(run_settings, llm, scenario["topic"], scenario["url"], auto_approve=True, quiet=quiet)
    started = time.time()
    try:
        run.execute()
    except Exception as error:  # 평가 전체가 한 건 때문에 멈추지 않게 한다
        run.state["aborted"] = f"내부 오류: {type(error).__name__}: {error}"
        run.save()
    result = measure(run.state, run.run_dir)
    result.update({"scenario": scenario["id"], "setting": setting_key, "run_id": run.state["run_id"],
                   "expect": scenario["expect"], "outcome_ok": None, "wall_seconds": round(time.time() - started, 1)})
    result["outcome_ok"] = outcome_ok(scenario["expect"], result)
    return result


def load_results() -> list[dict]:
    return json.loads(RESULT_FILE.read_text(encoding="utf-8"))["runs"] if RESULT_FILE.is_file() else []


def save_results(runs: list[dict]) -> None:
    payload = {"generated": datetime.now().isoformat(timespec="seconds"), "runs": runs}
    RESULT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_run(args) -> int:
    config = json.loads(SCENARIO_FILE.read_text(encoding="utf-8"))
    wanted_settings = args.settings.split(",") if args.settings else list(config["settings"])
    wanted_scenarios = args.scenarios.split(",") if args.scenarios else [s["id"] for s in config["scenarios"]]
    settings = get_settings()
    llm = get_llm(settings)
    runs = [r for r in load_results() if not (r["scenario"] in wanted_scenarios and r["setting"] in wanted_settings)]
    total = len(wanted_scenarios) * len(wanted_settings)
    done = 0
    for scenario in config["scenarios"]:
        if scenario["id"] not in wanted_scenarios:
            continue
        for key in wanted_settings:  # 같은 시나리오 안에서 A → B 순서: B가 A의 캐시를 재사용한다
            done += 1
            print(f"[{done}/{total}] {scenario['id']} · 설정 {key} · {scenario['topic']}", flush=True)
            result = run_one(settings, llm, scenario, key, config["settings"][key])
            runs.append(result)
            save_results(runs)
            print(f"    → {result['stage']} / 사실 {result['facts']} / 인용일치 {result['quote_match']}/{result['facts']} / "
                  f"재작업 {result['rework']} / {result['seconds']}초 / 토큰 {result['tokens']:,}"
                  + (f" / {result['aborted']}" if result["aborted"] else ""), flush=True)
            time.sleep(args.pause)
    write_report(config, runs)
    print(f"\n보고서: {REPORT_FILE}")
    return 0


# ---------------------------------------------------------------- 보고서
def pct(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "-"


def avg(values) -> float:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else 0.0


def setting_summary(runs: list[dict]) -> dict:
    positives = [r for r in runs if r["expect"] == "complete"]
    negatives = [r for r in runs if r["expect"] == "abort"]
    facts = sum(r["facts"] for r in runs)
    return {
        "n": len(runs),
        "complete": pct(sum(r["outcome_ok"] for r in positives), len(positives)),
        "negative_ok": pct(sum(r["outcome_ok"] for r in negatives), len(negatives)),
        "quote_rate": pct(sum(r["quote_match"] for r in runs), facts),
        "unsupported": sum(r["unsupported_sentences"] for r in runs),
        "undated": sum(r["undated_facts"] for r in runs),
        "rejected": sum(r["rejected_attempts"] for r in runs),
        "rework": avg(r["rework"] for r in runs),
        "seconds": avg(r["seconds"] for r in runs),
        "tokens": avg(r["tokens"] for r in runs),
        "cost": sum(r["cost_usd"] for r in runs),
        "retries": sum(r["llm_retries"] for r in runs),
        "errors": sum(r["tool_errors"] for r in runs),
    }


def failure_rows(runs: list[dict]) -> list[tuple]:
    """자동으로 감지되는 이상 징후를 (시나리오, 설정, 단계, 증상, 가능한 원인) 행으로 모은다."""
    rows = []
    for r in sorted(runs, key=lambda x: (x["scenario"], x["setting"])):
        tag = (r["scenario"], r["setting"])
        if r["aborted"]:
            expected = "정상(기대한 중단)" if r["expect"] == "abort" else "실패"
            reason = r["aborted"].removeprefix("중단: ")[:90]
            cause = "근거 부족 시 초안을 쓰지 않는 규칙이 작동" if r["expect"] == "abort" else "중단 시점 단계 확인 필요"
            rows.append((*tag, r["stage"], f"중단: {reason} [{expected}]", cause))
        if r["quote_match"] < r["facts"]:
            rows.append((*tag, "research", f"원문에 없는 인용 {r['facts'] - r['quote_match']}건이 사실로 기록됨", "기계 검증이 꺼져 있어 환각 인용이 통과" if r["setting"] == "B" else "검증 켠 상태에서 발생 — 검증 로직 점검"))
        for reason in r["rejected_reasons"]:
            rows.append((*tag, "research", f"기록 거부: {reason}", "모델이 원문에서 글자 그대로 복사하지 않음/미열람 URL 인용"))
        if r["undated_facts"]:
            rows.append((*tag, "research", f"발행일 없는 사실 {r['undated_facts']}건", "페이지에 날짜 메타가 없음(fetch_page 날짜 추출 한계)"))
        if r["tool_errors"] > r["rejected_attempts"]:
            rows.append((*tag, "research", f"도구 오류 {r['tool_errors'] - r['rejected_attempts']}건(거부 제외)", "페이지 열람 실패·본문 비어 있음·검색 오류"))
        if r["unsupported_sentences"]:
            rows.append((*tag, "write", f"근거 ID 없는/잘못된 문장 {r['unsupported_sentences']}건", "작가가 사실 목록 밖의 내용을 씀"))
        if r["final_verdict"] == "reject":
            rows.append((*tag, "check", f"재작업 상한 후에도 반려 지적 {r['final_verdict_issues']}건 남음({', '.join(r['verdict_issue_types'])})", "작가가 지적을 반영하지 못함/사실 부족"))
        elif r["rework"]:
            rows.append((*tag, "check", f"반려 후 재작업 {r['rework']}회로 통과({', '.join(r['verdict_issue_types'])})", "첫 초안의 과장·근거 부족을 검수가 잡음(정상 작동)"))
        if r["llm_retries"] or r["fallbacks"]:
            rows.append((*tag, "llm", f"LLM 재시도 {r['llm_retries']}회, 대체 모델 {r['fallbacks']}회", "모델 과부하(503)·한도(429)"))
        if r["cards"] and not 5 <= r["cards"] <= 9:
            rows.append((*tag, "write", f"카드 {r['cards']}장(5~9장 범위 밖)", "작가가 분량 규칙을 어김"))
    return rows


def read_memo() -> str | None:
    """사람이 쓴 분석 메모(자리표시자가 아닌 것)를 보고서에서 꺼낸다. run/report가 다시 만들어도 지우지 않기 위해서다."""
    if not REPORT_FILE.is_file():
        return None
    text = REPORT_FILE.read_text(encoding="utf-8")
    if "## 분석 메모" not in text:
        return None
    memo = text.split("## 분석 메모", 1)[1]
    return None if "_(실행 후 작성)_" in memo else memo


def write_report(config: dict, runs: list[dict]) -> None:
    memo = read_memo()
    lines = ["# 평가 보고서", "",
             f"생성: {datetime.now().strftime('%Y-%m-%d %H:%M')} · 원자료: [results.json](results.json) · 시나리오: [scenarios.json](scenarios.json)", "",
             "방법: 시나리오 × 설정 조합을 자동 승인으로 1회씩 실행. 검색·페이지 결과는 캐시로 고정(같은 시나리오의 두 번째 설정은 첫 번째가 받은 자료를 재사용). "
             "인용 일치와 근거 없는 문장은 평가기가 저장된 원문과 초안에서 **독립적으로 다시 계산**했다. "
             "LLM 응답의 무작위성은 남아 있으므로 각 칸은 표본 1개다.", ""]
    lines += ["## 설정", "", "| 설정 | 내용 |", "| --- | --- |"]
    for key, s in config["settings"].items():
        lines.append(f"| {key} | {s['label']} |")
    lines += ["", "## 시나리오", "", "| ID | 주제 | 기대 결과 | 목적 |", "| --- | --- | --- | --- |"]
    for s in config["scenarios"]:
        lines.append(f"| {s['id']} | {s['topic']} | {'게시 완료' if s['expect'] == 'complete' else '근거 부족으로 중단'} | {s['purpose']} |")

    lines += ["", "## 시나리오별 결과", "",
              "| 시나리오 | 설정 | 결과 | 사실 | 인용 일치 | 거부된 기록 | 근거 없는 문장 | 재작업 | 시간(초) | 토큰 | 호출 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in sorted(runs, key=lambda x: (x["scenario"], x["setting"])):
        if r["published"]:
            label = "게시" if r["final_verdict"] == "pass" else f"게시(반려 {r['final_verdict_issues']}건 남음)"
        else:
            label = "중단"
        outcome = ("✅ " if r["outcome_ok"] else "❌ ") + label
        lines.append(f"| {r['scenario']} | {r['setting']} | {outcome} | {r['facts']} | {r['quote_match']}/{r['facts']} | {r['rejected_attempts']} | "
                     f"{r['unsupported_sentences']} | {r['rework']} | {r['seconds']} | {r['tokens']:,} | LLM {r['llm_calls']} · 검색 {r['tool_calls'].get('web_search', 0)} · 열람 {r['tool_calls'].get('fetch_page', 0)} |")

    lines += ["", "## 설정 비교", "", "| 지표 | " + " | ".join(f"{k}. {v['label']}" for k, v in config["settings"].items()) + " |",
              "| --- | " + " | ".join("---" for _ in config["settings"]) + " |"]
    summaries = {k: setting_summary([r for r in runs if r["setting"] == k]) for k in config["settings"]}
    rows = [("실행 수", "n", str), ("깨끗한 완료율(게시+검수 통과+카드 5~9장, 완료 기대 시나리오)", "complete", str), ("중단 기대 시나리오 정상 중단", "negative_ok", str),
            ("인용 검증 통과율(독립 재대조)", "quote_rate", str), ("근거 없는 문장 합계", "unsupported", str), ("발행일 없는 사실 합계", "undated", str),
            ("기록 거부 합계", "rejected", str), ("평균 재작업(회)", "rework", lambda v: f"{v:.1f}"), ("평균 활성 시간(초)", "seconds", lambda v: f"{v:.1f}"),
            ("평균 토큰", "tokens", lambda v: f"{v:,.0f}"), ("비용 합계(USD)", "cost", lambda v: f"${v:.4f}"),
            ("LLM 재시도 합계", "retries", str), ("도구 오류 합계(거부 포함)", "errors", str)]
    for label, key, fmt in rows:
        lines.append(f"| {label} | " + " | ".join(fmt(summaries[k][key]) for k in config["settings"]) + " |")

    lines += ["", "## 인수 기준 점검", ""]
    base = [r for r in runs if r["setting"] == "A"]
    ok_count = sum(r["outcome_ok"] for r in base)
    facts = sum(r["facts"] for r in base)
    matched = sum(r["quote_match"] for r in base)
    unsupported = sum(r["unsupported_sentences"] for r in base)
    lines += ["| 기준(설정 A 기준) | 목표 | 측정 | 판정 |", "| --- | --- | --- | --- |",
              f"| 승인 외 사람 개입 없이 기대 결과 달성 | 시나리오 5개 중 4개 이상 | {ok_count}/{len(base)} | {'통과' if len(base) >= 5 and ok_count >= 4 else ('미달' if len(base) >= 5 else '시나리오 부족')} |",
              f"| 인용 검증 통과율 | 90% 이상 | {pct(matched, facts)} | {'통과' if facts and matched / facts >= 0.9 else '미달'} |",
              f"| 출처 없는 사실 | 0건 | 원문 불일치 인용 {facts - matched}건 | {'통과' if facts == matched else '미달'} |",
              f"| 근거 없는 문장(코드 재계산) | 0건 | {unsupported}건 | {'통과' if unsupported == 0 else '미달'} |"]

    lines += ["", "## 실패·이상 사례 (자동 감지)", "", "| 시나리오 | 설정 | 단계 | 증상 | 가능한 원인 |", "| --- | --- | --- | --- | --- |"]
    for row in failure_rows(runs):
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in row) + " |")
    lines += ["", "> 위 표는 코드가 감지한 사실만 담았다. 원인 분석과 개선 조치는 사람이 읽고 아래에 덧붙인다.", "", "## 분석 메모", "", "_(실행 후 작성)_", ""]
    text = "\n".join(lines)
    if memo:
        text = text.split("## 분석 메모", 1)[0] + "## 분석 메모" + memo
    REPORT_FILE.write_text(text, encoding="utf-8")


def cmd_report(_args) -> int:
    config = json.loads(SCENARIO_FILE.read_text(encoding="utf-8"))
    runs = load_results()
    if not runs:
        print("results.json이 비어 있습니다. 먼저 run을 실행하세요.")
        return 1
    for r in runs:  # 성공 기준이 바뀌어도 저장된 원자료로 다시 판정한다
        r["outcome_ok"] = outcome_ok(r["expect"], r)
    save_results(runs)
    write_report(config, runs)
    print(f"보고서: {REPORT_FILE}")
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="evaluate")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("--settings", help="예: A,B")
    run_p.add_argument("--scenarios", help="예: S1,S2")
    run_p.add_argument("--pause", type=float, default=5.0, help="실행 사이 대기(초)")
    sub.add_parser("report")
    args = parser.parse_args(argv)
    return cmd_run(args) if args.cmd == "run" else cmd_report(args)


if __name__ == "__main__":
    sys.exit(main())
