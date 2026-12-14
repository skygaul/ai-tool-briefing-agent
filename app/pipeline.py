"""에이전트 파이프라인: 계획 → 승인1 → 조사 루프 → 초안 → 검수(재작업) → 승인2 → 게시.

- 상태는 단계마다 data/runs/{run_id}/state.json에 저장하고, `resume`으로 마지막 완료 단계 다음부터 이어 간다.
  (조사 루프 한가운데에서 끊기면 조사 단계를 처음부터 다시 한다. 단계 단위 재개다.)
- 종료 조건: 조사 검색·열람 합계, 재작업 횟수, 실행당 활성 시간, 토큰 상한. 걸리면 중단하고 이유를 보여 준다.
- 사람 승인 지점 2곳. 승인 없이는 publish_briefing을 호출하지 않는다.
- 모든 LLM·도구 호출은 trace.jsonl에 시간·토큰과 함께 남긴다.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path

from .agents import planner_prompt, system_prompt
from .config import Settings
from .llm import LLM, LLMError, assistant_msg, tool_msg, user_msg
from .cardnews import render_cardnews
from .formats import FORMAT_LABELS
from .render import draft_issues, parse_draft, render_briefing
from .tools import Toolbox, write_atomic

STAGES = ["created", "planned", "plan_approved", "researched", "drafted", "checked", "final_approved", "published"]
MAX_RESEARCH_TURNS = 14
SUPPLEMENT_BUDGET = 4


class Abort(Exception):
    """사람의 중단이나 근거 부족 등으로 실행을 멈춘다."""


class LimitReached(Exception):
    """시간·토큰 상한에 도달했다."""


def parse_json(text: str):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start:end + 1])
        raise


def clip(value, n=90) -> str:
    text = str(value).replace("\n", " ")
    return text if len(text) <= n else text[: n - 1] + "…"


def new_state(topic: str, url: str | None, run_id: str, formats=()) -> dict:
    return {
        "run_id": run_id, "topic": topic, "url": url, "formats": list(formats), "today": date.today().isoformat(),
        "created": datetime.now().isoformat(timespec="seconds"), "stage": "created",
        "plan": None, "facts": [], "rejected_facts": [], "pages": {},
        "draft": "", "verdicts": [], "rework_count": 0, "user_edits": [],
        "approvals": {}, "output_path": None, "cardnews_path": None, "aborted": None,
        "metrics": {
            "active_seconds": 0.0, "tokens": {"input": 0, "output": 0, "thinking": 0}, "cost_usd": 0.0,
            "llm_calls": 0, "llm_retries": 0, "fallbacks": 0,
            "tool_calls": {"web_search": 0, "fetch_page": 0, "record_fact": 0}, "tool_errors": 0, "search_credits": 0,
            "by_stage": {},
        },
    }


class Run:
    def __init__(self, settings: Settings, llm: LLM, run_dir: Path, state: dict, *, auto_approve: bool = False, quiet: bool = False):
        self.settings = settings
        self.llm = llm
        self.run_dir = run_dir
        self.state = state
        self.auto = auto_approve
        self.quiet = quiet
        self.phase = "setup"
        self.toolbox = Toolbox(settings, run_dir, state)
        self.toolbox.preferred_domains = list((state.get("plan") or {}).get("preferred_domains", []))

    # ------------------------------------------------------------ 생성·로드
    @classmethod
    def create(cls, settings: Settings, llm: LLM, topic: str, url: str | None = None, formats=(), **kwargs) -> "Run":
        moment = datetime.now()
        while True:  # 같은 초에 만든 다른 실행의 폴더를 덮어쓰지 않도록, 이미 있으면 다음 초로 넘긴다
            run_id = moment.strftime("%Y%m%d-%H%M%S")
            run_dir = settings.data_dir / "runs" / run_id
            try:
                run_dir.mkdir(parents=True)
                break
            except FileExistsError:
                moment += timedelta(seconds=1)
        run = cls(settings, llm, run_dir, new_state(topic, url, run_id, formats), **kwargs)
        run.save()
        return run

    @classmethod
    def load(cls, settings: Settings, llm: LLM, run_id: str, **kwargs) -> "Run":
        run_dir = settings.data_dir / "runs" / run_id
        state_path = run_dir / "state.json"
        if not state_path.is_file():
            raise Abort(f"실행 기록이 없습니다: {run_id}")
        return cls(settings, llm, run_dir, json.loads(state_path.read_text(encoding="utf-8")), **kwargs)

    # ------------------------------------------------------------ 저장·로그
    def save(self) -> None:
        self.state["metrics"]["search_credits"] = max(self.state["metrics"]["search_credits"], self.toolbox.credits)
        write_atomic(self.run_dir / "state.json", json.dumps(self.state, ensure_ascii=False, indent=2))
        write_atomic(self.run_dir / "facts.json", json.dumps(self.state["facts"], ensure_ascii=False, indent=2))
        if self.state["draft"]:
            write_atomic(self.run_dir / "draft.md", self.state["draft"])

    def say(self, message: str = "") -> None:
        if not self.quiet:
            print(message, flush=True)

    def log(self, event: str, **fields) -> None:
        record = {"ts": datetime.now().isoformat(timespec="seconds"), "stage": self.phase, "event": event, **fields}
        with (self.run_dir / "trace.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def reached(self, stage: str) -> bool:
        return STAGES.index(self.state["stage"]) >= STAGES.index(stage)

    def set_stage(self, stage: str) -> None:
        self.state["stage"] = stage
        self.save()

    # ------------------------------------------------------------ 한도·호출
    def _add_metrics(self, seconds: float, usage=None) -> None:
        m = self.state["metrics"]
        m["active_seconds"] += seconds
        by = m["by_stage"].setdefault(self.phase, {"seconds": 0.0, "tokens": 0})
        by["seconds"] += seconds
        if usage:
            for key in ("input", "output", "thinking"):
                m["tokens"][key] += getattr(usage, key)
            by["tokens"] += usage.total
            m["cost_usd"] += (usage.input * self.settings.price_in_per_m + (usage.output + usage.thinking) * self.settings.price_out_per_m) / 1e6

    def check_limits(self) -> None:
        m = self.state["metrics"]
        if m["active_seconds"] > self.settings.run_seconds:
            raise LimitReached(f"실행 시간 상한({self.settings.run_seconds}초)에 도달했습니다.")
        total = sum(m["tokens"].values())
        if total > self.settings.max_tokens:
            raise LimitReached(f"토큰 상한({self.settings.max_tokens:,})에 도달했습니다.")

    def call_llm(self, role: str, system: str, messages: list[dict], tools=None, json_mode=False):
        self.check_limits()
        response = self.llm.generate(model=self.settings.model_for(role), system=system, messages=messages, tools=tools, json_mode=json_mode)
        m = self.state["metrics"]
        m["llm_calls"] += 1
        m["llm_retries"] += response.retries
        m["fallbacks"] += int(response.fallback_used)
        self._add_metrics(response.seconds, response.usage)
        self.log("llm_call", role=role, model=response.model, seconds=round(response.seconds, 2), usage=response.usage.as_dict(),
                 retries=response.retries, fallback=response.fallback_used, tool_calls=[c.name for c in response.tool_calls])
        return response

    def run_tool(self, name: str, args: dict) -> dict:
        self.check_limits()
        result, seconds = self.toolbox.execute(name, args)
        m = self.state["metrics"]
        m["tool_calls"][name] = m["tool_calls"].get(name, 0) + 1
        m["tool_errors"] += int("error" in result or result.get("ok") is False)
        m["search_credits"] = self.toolbox.credits
        self._add_metrics(seconds)
        summary = self._summarize(name, result)
        self.log("tool_call", tool=name, args=args, seconds=round(seconds, 2), result=summary)
        self.say(f"  · {name}({clip(json.dumps(args, ensure_ascii=False), 70)}) → {summary} ({seconds:.1f}초)")
        return result

    @staticmethod
    def _summarize(name: str, result: dict) -> str:
        if "error" in result:
            return f"오류: {clip(result['error'], 80)}"
        if name == "web_search":
            return f"{len(result.get('results', []))}건" + (" (캐시)" if result.get("cached") else "")
        if name == "fetch_page":
            return f"{clip(result.get('title') or '제목 없음', 40)} / 날짜 {result.get('published') or '없음'} / {len(result.get('text', ''))}자"
        if name == "record_fact":
            return f"기록 {result.get('id')}" if result.get("ok") else f"거부: {clip(result.get('error'), 60)}"
        return "완료"

    # ------------------------------------------------------------ 사람 입력
    def ask(self, prompt: str) -> str:
        if self.auto:
            self.say(f"{prompt}[자동 승인]")
            return ""
        try:
            return input(prompt).strip()
        except EOFError:
            raise Abort("입력을 받을 수 없어 승인 단계에서 중단했습니다.")

    # ------------------------------------------------------------ 1. 계획
    def stage_plan(self) -> None:
        self.phase = "plan"
        self.say("\n[1] 조사 계획 세우기")
        s = self.state
        prompt = f"주제: {s['topic']}\n공식 URL(선택): {s['url'] or '없음'}"
        response = self.call_llm("researcher", planner_prompt(s["today"]), [user_msg(prompt)], json_mode=True)
        try:
            plan = parse_json(response.text)
        except json.JSONDecodeError:
            retry = self.call_llm("researcher", planner_prompt(s["today"]), [user_msg(prompt + "\n\nJSON 객체만 출력하세요.")], json_mode=True)
            plan = parse_json(retry.text)
        queries = [str(q).strip() for q in plan.get("queries", []) if str(q).strip()][:5]
        domains = [str(d).strip().lower() for d in plan.get("preferred_domains", []) if re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.[a-z]{2,}", str(d).strip().lower())][:3]
        if s["url"]:
            host = (urllib.parse.urlparse(s["url"]).hostname or "").lower().removeprefix("www.")
            if host and host not in domains:
                domains.insert(0, host)
        if not queries:
            raise Abort("조사 계획에 검색어가 없습니다.")
        s["plan"] = {"queries": queries, "preferred_domains": domains, "source_types": plan.get("source_types", []),
                     "notes": str(plan.get("notes", "")), "user_notes": []}
        self.toolbox.preferred_domains = domains
        self.set_stage("planned")

    # ------------------------------------------------------------ 승인 1
    def stage_approve_plan(self) -> None:
        self.phase = "approve_plan"
        plan = self.state["plan"]
        self.say("\n★ 승인 1: 조사 계획 확인")
        self.say("  검색어: " + " / ".join(plan["queries"]))
        self.say("  우선 도메인: " + (", ".join(plan["preferred_domains"]) or "(없음)"))
        reply = self.ask("  승인: Enter / 수정 지시: 내용 입력 / 중단: q > ")
        if reply.lower() == "q":
            raise Abort("사용자가 승인 1에서 중단했습니다.")
        if reply:
            plan["user_notes"].append(reply)
        self.state["approvals"]["plan"] = "auto" if self.auto else "human"
        self.log("approval", which="plan", mode=self.state["approvals"]["plan"], note=reply)
        self.set_stage("plan_approved")

    # ------------------------------------------------------------ 2. 조사 루프
    def research(self, instruction: str, budget: int) -> str:
        system = system_prompt("researcher", self.state["today"], budget)
        self.toolbox.set_budget(budget)
        messages = [user_msg(instruction)]
        tools = self.toolbox.specs(["web_search", "fetch_page", "record_fact"])
        final_text = ""
        for turn in range(1, MAX_RESEARCH_TURNS + 1):
            response = self.call_llm("researcher", system, messages, tools=tools)
            messages.append(assistant_msg(response))
            final_text = response.text or final_text
            if not response.tool_calls:
                break
            results = [{"name": c.name, "response": self.run_tool(c.name, c.args)} for c in response.tool_calls]
            messages.append(tool_msg(results))
            self.save()
        else:
            self.log("research_turn_cap", turns=MAX_RESEARCH_TURNS)
            self.say("  (조사 턴 상한에 도달해 지금까지의 결과로 진행합니다)")
        return final_text

    def stage_research(self) -> None:
        self.phase = "research"
        s = self.state
        plan = s["plan"]
        self.say(f"\n[2] 조사 루프 (검색·열람 예산 {self.settings.max_tool_calls}회)")
        instruction = (
            f"주제: {s['topic']}\n공식 URL(선택): {s['url'] or '없음'}\n"
            f"승인된 계획:\n- 검색어: {json.dumps(plan['queries'], ensure_ascii=False)}\n"
            f"- preferred_domains: {json.dumps(plan['preferred_domains'], ensure_ascii=False)}\n"
            f"- 사용자 지시: {json.dumps(plan['user_notes'], ensure_ascii=False)}\n\n"
            "계획에 따라 조사하고, 확인한 사실을 record_fact로 기록하세요."
        )
        report = self.research(instruction, self.settings.max_tool_calls)
        if len(s["facts"]) < 3:
            self.say(f"  사실이 {len(s['facts'])}개뿐이라 보강 조사를 합니다 (예산 {SUPPLEMENT_BUDGET}회)")
            self.research(
                instruction + f"\n\n지금까지 기록된 사실은 {len(s['facts'])}개입니다. 아직 열지 않은 공식 출처를 찾아 3개 이상이 되도록 보강하세요.",
                SUPPLEMENT_BUDGET,
            )
        self.say(f"  → 기록된 사실 {len(s['facts'])}개, 원문 검증 실패로 제외 {len(s['rejected_facts'])}건")
        if report:
            self.say(f"  리서처 보고: {clip(report, 200)}")
        if len(s["facts"]) < 3:
            raise Abort("근거 부족: 원문으로 검증된 사실이 3개 미만입니다. 초안을 쓰지 않고 중단합니다.")
        self.set_stage("researched")

    # ------------------------------------------------------------ 3. 초안
    def fact_view(self, usable_only: bool = False) -> list[dict]:
        keys = ("id", "claim", "quote", "source_title", "source_url", "published", "date_kind", "official")
        facts = self.usable_facts() if usable_only else self.state["facts"]
        return [{k: f.get(k) for k in keys} for f in facts]

    def usable_facts(self) -> list[dict]:
        """작가가 근거로 쓸 수 있는 사실: 날짜가 확인되고 인용이 원문과 일치하는 것."""
        return [f for f in self.state["facts"] if f.get("published") and f.get("quote_verified")]

    def ensure_usable_facts(self) -> None:
        """날짜가 확인된 사실이 3개 미만이면 쓸 근거가 없다. 한 번 보강 조사하고, 그래도 부족하면 중단한다.

        이유: 날짜 없는 근거만으로 글을 쓰게 하면 작가가 형식을 잃은 초안을 내고(평가 S2), 검수 재작업이 헛돈다.
        """
        s = self.state
        if len(self.usable_facts()) >= 3:
            return
        self.say(f"  날짜가 확인된 사실이 {len(self.usable_facts())}개뿐이라 보강 조사를 합니다 (예산 {SUPPLEMENT_BUDGET}회)")
        self.phase = "research"
        self.research(
            f"주제: {s['topic']}\n지금까지 기록된 사실 {len(s['facts'])}개 중 날짜가 확인된 것은 {len(self.usable_facts())}개입니다. "
            "날짜가 없는 사실은 글의 근거로 쓸 수 없습니다. 릴리스 노트라면 날짜 제목 아래 항목의 문장을 인용하고, "
            "아니면 발행일이 확인되는 다른 공식 출처를 찾아 날짜가 확인된 사실을 3개 이상으로 만드세요.", SUPPLEMENT_BUDGET)
        self.save()
        if len(self.usable_facts()) < 3:
            raise Abort(f"근거 부족: 날짜가 확인된 사실이 {len(self.usable_facts())}개뿐입니다(3개 필요). 날짜 없는 근거로는 초안을 쓰지 않고 중단합니다.")

    def stage_write(self, rework: list[dict] | None = None) -> None:
        if not rework:
            self.ensure_usable_facts()
        self.phase = "write" if not rework else "rework"
        s = self.state
        formats = tuple(s.get("formats") or ())
        self.say("\n[3] 각도와 카드뉴스 초안 작성" + ("".join(f" + {FORMAT_LABELS[f]}" for f in formats)) if not rework else f"  → 초안 수정 ({len(rework)}건 반영)")
        prompt = f"주제: {s['topic']}\n\n사실 목록(JSON):\n{json.dumps(self.fact_view(usable_only=True), ensure_ascii=False, indent=1)}\n"
        if rework:
            prompt += (f"\n## 재작업 요청\n이전 초안:\n{s['draft']}\n\n지적 사항(JSON):\n{json.dumps(rework, ensure_ascii=False, indent=1)}\n"
                       "지적된 문장만 고치고 전체 초안을 다시 출력하세요.")
        else:
            prompt += "\n각도 3가지, 카드뉴스 초안, 플랫폼 글(Instagram, Facebook, Threads, X)을 쓰세요."
            if formats:
                prompt += " " + " ".join(f"{FORMAT_LABELS[f]}도 쓰세요." for f in formats)
        system = system_prompt("writer", s["today"], formats=formats)
        response = self.call_llm("writer", system, [user_msg(prompt)])
        draft = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", response.text.strip())
        if not parse_draft(draft)["card_list"]:  # 카드가 하나도 파싱되지 않으면 형식을 잃은 것이므로 한 번 다시 요청한다
            retry = self.call_llm("writer", system, [user_msg(prompt + "\n\n지정된 구성(# 각도 3가지 → # 선택한 각도와 이유 → # 카드뉴스 초안 → # 플랫폼 글 → # 쓰지 못한 내용)과 "
                                                                    "`## 카드 N` + `제목:` + `강조:` + `본문:` 형식과 `# 플랫폼 글`의 네 블록" + "".join(f"과 `# {FORMAT_LABELS[f]}`" for f in formats) + "을 반드시 지키세요. 근거가 부족한 문장은 빼되 카드는 5장 이상 유지하세요.")])
            draft = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", retry.text.strip())
        s["draft"] = draft
        self.set_stage("drafted" if not rework else s["stage"])

    # ------------------------------------------------------------ 4. 검수
    def check(self) -> dict:
        self.phase = "check"
        s = self.state
        pre = draft_issues(s["draft"], s["facts"], formats=tuple(s.get("formats") or ()))
        round_no = len(s["verdicts"]) + 1
        prompt = (f"판정 회차: {round_no}\n\n사실 목록(JSON):\n{json.dumps(self.fact_view(), ensure_ascii=False, indent=1)}\n\n"
                  f"초안:\n{s['draft']}\n\n코드가 미리 찾은 문제(JSON):\n{json.dumps(pre, ensure_ascii=False, indent=1)}\n")
        system = system_prompt("checker", s["today"], formats=tuple(s.get("formats") or ()))
        response = self.call_llm("checker", system, [user_msg(prompt)], json_mode=True)
        try:
            raw = parse_json(response.text)
        except json.JSONDecodeError:
            retry = self.call_llm("checker", system, [user_msg(prompt + "\n\n판정 JSON 객체만 출력하세요.")], json_mode=True)
            raw = parse_json(retry.text)
        issues = list(pre)
        seen = {(i["where"], i["type"]) for i in issues}
        for item in raw.get("issues", []) or []:
            if not isinstance(item, dict):
                continue
            issue = {
                "where": str(item.get("where", "")), "sentence": str(item.get("sentence", ""))[:200],
                "type": str(item.get("type", "no_basis")), "detail": str(item.get("detail", "")),
                "route_to": item.get("route_to") if item.get("route_to") in ("writer", "researcher") else "writer", "source": "llm",
            }
            if (issue["where"], issue["type"]) not in seen:
                seen.add((issue["where"], issue["type"]))
                issues.append(issue)
        unchecked = [str(u) for u in (raw.get("unchecked") or [])]
        verdict = {
            "verdict": "reject" if (issues or unchecked) else "pass", "round": round_no,
            "checked_sentences": raw.get("checked_sentences"), "issues": issues, "unchecked": unchecked,
        }
        self.log("verdict", round=round_no, verdict=verdict["verdict"], issues=len(issues))
        self.say(f"  검수 {round_no}회차: {'통과' if verdict['verdict'] == 'pass' else '반려'} (지적 {len(issues)}건)")
        for issue in issues[:6]:
            self.say(f"    - [{issue['type']}→{issue['route_to']}] {issue['where']}: {clip(issue['detail'], 80)}")
        return verdict

    def stage_check_loop(self) -> None:
        s = self.state
        self.say("\n[4] 팩트체크")
        while True:
            verdict = self.check()
            s["verdicts"].append(verdict)
            self.save()
            if verdict["verdict"] == "pass":
                break
            if s["rework_count"] >= self.settings.max_rework:
                self.say(f"  재작업 상한({self.settings.max_rework}회)에 도달했습니다. 남은 지적은 승인 단계에서 사람이 확인합니다.")
                break
            s["rework_count"] += 1
            self.say(f"  재작업 {s['rework_count']}/{self.settings.max_rework}")
            if any(i["route_to"] == "researcher" for i in verdict["issues"]):
                self.phase = "research"
                self.research(
                    f"주제: {s['topic']}\n팩트체커가 사실 보강을 요구했습니다. 지적 사항:\n"
                    f"{json.dumps([i for i in verdict['issues'] if i['route_to'] == 'researcher'], ensure_ascii=False, indent=1)}\n"
                    "필요한 사실만 새로 조사해 record_fact로 기록하세요.", SUPPLEMENT_BUDGET)
            self.stage_write(rework=verdict["issues"])
        if not parse_draft(s["draft"])["card_list"]:
            # 카드가 하나도 없는 초안은 사람이 승인할 대상이 아니다(자동 승인이면 빈 페이지가 게시된다).
            raise Abort("초안에 카드가 없어 승인 단계로 넘기지 않고 중단합니다. 근거 사실이 부족하거나 작가가 형식을 지키지 못했습니다.")
        self.set_stage("checked")

    # ------------------------------------------------------------ 승인 2
    def show_final(self) -> None:
        s = self.state
        last = s["verdicts"][-1] if s["verdicts"] else None
        self.say("\n★ 승인 2: 최종본 확인")
        self.say(f"  사실 {len(s['facts'])}개 / 제외된 시도 {len(s['rejected_facts'])}건 / 재작업 {s['rework_count']}회")
        for f in s["facts"]:
            self.say(f"  [{f['id']}] {clip(f['claim'], 70)} ({f['published'] or '날짜 없음'})")
        if last:
            self.say(f"  검수 결과: {'통과' if last['verdict'] == 'pass' else '반려 지적 ' + str(len(last['issues'])) + '건 남음'}")
        self.say("\n" + s["draft"] + "\n")

    def stage_approve_final(self) -> None:
        self.phase = "approve_final"
        s = self.state
        edits = 0
        while True:
            self.show_final()
            reply = self.ask("  승인: Enter / 수정 요청: 내용 입력 / 중단: q > ")
            if reply == "":
                break
            if reply.lower() == "q":
                raise Abort("사용자가 승인 2에서 중단했습니다.")
            if edits >= 2:
                self.say("  수정 요청은 최대 2회입니다. 승인하거나 q로 중단하세요.")
                continue
            edits += 1
            s["user_edits"].append(reply)
            self.stage_write(rework=[{"where": "사용자 요청", "type": "user_request", "detail": reply, "route_to": "writer"}])
            s["verdicts"].append(self.check())
            self.save()
        s["approvals"]["final"] = "auto" if self.auto else "human"
        self.log("approval", which="final", mode=s["approvals"]["final"])
        self.set_stage("final_approved")

    # ------------------------------------------------------------ 게시
    def stage_publish(self) -> None:
        self.phase = "publish"
        s = self.state
        self.say("\n[5] 브리핑 페이지 조립·게시")
        page = render_briefing(s)
        result = self.toolbox.publish_briefing(page, s["run_id"], approved=s["stage"] == "final_approved")
        self.log("tool_call", tool="publish_briefing", result=result)
        if "error" in result:
            raise Abort(f"게시 실패: {result['error']}")
        if not Path(result["path"]).is_file():
            raise Abort("게시 도구는 성공이라고 했지만 파일이 없습니다.")
        s["output_path"] = result["path"]
        self.say(f"  결과 파일: {result['path']} ({result['bytes']:,}바이트)")
        self.publish_cardnews()
        self.set_stage("published")

    def publish_cardnews(self) -> None:
        """카드 이미지·플랫폼 글 페이지를 함께 게시한다. 이 페이지가 실패해도 브리핑 게시는 막지 않고 이유를 남긴다."""
        s = self.state
        try:
            result = self.toolbox.publish_cardnews(render_cardnews(s), s["run_id"], approved=s["stage"] == "final_approved")
        except Exception as error:  # 렌더링 오류도 브리핑 결과를 잃게 하지 않는다
            result = {"error": f"{type(error).__name__}: {error}"}
        self.log("tool_call", tool="publish_cardnews", result=result)
        if "error" in result:
            self.say(f"  카드뉴스 페이지는 만들지 못했습니다: {result['error']}")
            return
        s["cardnews_path"] = result["path"]
        self.say(f"  카드뉴스 페이지: {result['path']} ({result['bytes']:,}바이트)")

    # ------------------------------------------------------------ 실행·요약
    def execute(self) -> int:
        steps = [
            ("planned", self.stage_plan), ("plan_approved", self.stage_approve_plan), ("researched", self.stage_research),
            ("drafted", self.stage_write), ("checked", self.stage_check_loop), ("final_approved", self.stage_approve_final),
            ("published", self.stage_publish),
        ]
        code = 0
        try:
            for stage, step in steps:
                if not self.reached(stage):
                    step()
        except Abort as error:
            self.state["aborted"] = f"중단: {error}"
            code = 1
        except LimitReached as error:
            self.state["aborted"] = f"종료 조건: {error}"
            code = 1
        except LLMError as error:
            self.state["aborted"] = f"LLM 오류: {error}"
            code = 1
        self.state["metrics"]["search_credits"] = self.toolbox.credits or self.state["metrics"]["search_credits"]
        self.save()
        if self.state["aborted"]:
            self.say(f"\n■ {self.state['aborted']}")
            self.say(f"  진행 단계: {self.state['stage']}. 이어서 하려면: python -m app.cli resume {self.state['run_id']}")
        self.print_summary()
        return code

    def print_summary(self) -> None:
        m = self.state["metrics"]
        tokens = m["tokens"]
        self.say("\n── 실행 요약 ──")
        self.say(f"  실행 ID {self.state['run_id']} / 단계 {self.state['stage']} / 활성 시간 {m['active_seconds']:.1f}초")
        self.say(f"  LLM 호출 {m['llm_calls']}회 (재시도 {m['llm_retries']}, 대체 모델 {m['fallbacks']}) / 토큰 입력 {tokens['input']:,} 출력 {tokens['output']:,} 사고 {tokens['thinking']:,} / 비용 ${m['cost_usd']:.4f}")
        self.say(f"  도구 호출 {m['tool_calls']} / 도구 오류 {m['tool_errors']} / 검색 크레딧 {m['search_credits']}")
        self.say(f"  사실 {len(self.state['facts'])}개 / 재작업 {self.state['rework_count']}회 / 결과 {self.state['output_path'] or '없음'}")
        slow = sorted(m["by_stage"].items(), key=lambda kv: kv[1]["seconds"], reverse=True)[:3]
        if slow:
            self.say("  느린 단계: " + ", ".join(f"{k} {v['seconds']:.1f}초" for k, v in slow))
