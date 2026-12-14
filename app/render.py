"""웹 편집자: LLM 없이 템플릿 코드로 승인된 내용을 브리핑 HTML로 조립한다 (결정적 처리).

초안 마크다운을 읽는 parse_draft와 구조 검사(draft_issues)도 여기에 둔다. 템플릿은 하네스의
`briefing-page` 스킬 자산을 그대로 쓴다.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

from .config import ROOT

TEMPLATE_PATH = ROOT / ".claude" / "skills" / "briefing-page" / "assets" / "briefing-template.html"
FACT_REF = re.compile(r"\[(f\d+)\]")
SECTION_KEYS = {"angles": "각도", "selection": "선택한 각도", "cards": "카드뉴스", "skipped": "쓰지 못한"}


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


def link_refs(escaped_text: str) -> str:
    """이스케이프된 텍스트의 [f3]를 출처 목록으로 이어지는 링크로 바꾼다."""
    return FACT_REF.sub(lambda m: f'<a href="#src-{m.group(1)}">[{m.group(1)}]</a>', escaped_text)


def parse_draft(md: str) -> dict:
    """작가의 초안 마크다운을 섹션과 카드로 나눈다."""
    sections = {key: "" for key in SECTION_KEYS}
    current = None
    buffers: dict[str, list[str]] = {key: [] for key in SECTION_KEYS}
    for line in md.splitlines():
        heading = re.match(r"^#\s+(?!#)(.+)$", line)
        if heading:
            title = heading.group(1)
            # "선택한 각도와 이유"는 "각도"도 포함하므로 더 긴(구체적인) 키워드부터 비교한다.
            by_specificity = sorted(SECTION_KEYS.items(), key=lambda kv: len(kv[1]), reverse=True)
            current = next((k for k, needle in by_specificity if needle in title), None)
            continue
        if current:
            buffers[current].append(line)
    for key in sections:
        sections[key] = "\n".join(buffers[key]).strip()

    cards = []
    blocks = re.split(r"^##\s*카드\s*(\d+)\s*$", sections["cards"], flags=re.MULTILINE)
    for i in range(1, len(blocks) - 1, 2):
        number, block = int(blocks[i]), blocks[i + 1]
        title = re.search(r"제목\s*[:：]\s*(.+)", block)
        body = re.search(r"본문\s*[:：]\s*(.+)", block, re.DOTALL)
        cards.append({
            "n": number,
            "title": title.group(1).strip() if title else "",
            "body": (body.group(1).strip() if body else block.strip()),
        })
    sections["card_list"] = cards
    return sections


def draft_issues(md: str, facts: list[dict]) -> list[dict]:
    """코드가 먼저 확인하는 구조·근거 ID 문제. 판정 JSON의 issues와 같은 형식으로 돌려준다."""
    issues: list[dict] = []
    parsed = parse_draft(md)
    cards = parsed["card_list"]
    by_id = {f["id"]: f for f in facts}
    # 날짜 없는 사실은 작가가 만들 수 없다. 날짜가 확인된 사실이 충분하면 그 문장을 빼면 되지만(writer),
    # 3개 미만이면 빼면 쓸 근거가 남지 않으므로 리서처가 날짜가 확인되는 출처를 찾아야 한다.
    dated = sum(1 for f in facts if f.get("published"))
    missing_date_route = "writer" if dated >= 3 else "researcher"
    if not 5 <= len(cards) <= 9:
        issues.append({"where": "카드뉴스 초안", "sentence": f"카드 {len(cards)}장", "type": "format",
                       "detail": "카드는 5~9장이어야 합니다.", "route_to": "writer", "source": "code"})
    unknown_seen: set[str] = set()
    for card in cards:
        for fid in FACT_REF.findall(card["title"] + " " + card["body"]):
            if fid not in by_id and fid not in unknown_seen:
                unknown_seen.add(fid)
                issues.append({"where": f"카드 {card['n']}", "sentence": f"[{fid}]", "type": "no_basis",
                               "detail": f"사실 목록에 없는 근거 ID {fid}를 썼습니다.", "route_to": "writer", "source": "code"})
            elif fid in by_id and not by_id[fid].get("published"):
                issues.append({"where": f"카드 {card['n']}", "sentence": f"[{fid}]", "type": "missing_date",
                               "detail": f"{fid}의 출처에서 날짜를 확인하지 못했습니다. 이 사실을 쓰지 말고 다른 사실로 바꾸거나 문장을 삭제하세요.",
                               "route_to": missing_date_route, "source": "code"})
        if not FACT_REF.search(card["body"]) and 1 < card["n"] < len(cards):
            issues.append({"where": f"카드 {card['n']}", "sentence": card["body"][:80], "type": "no_basis",
                           "detail": "사실 카드에 근거 사실 ID가 없습니다.", "route_to": "writer", "source": "code"})
    if not cards:
        issues.append({"where": "초안 전체", "sentence": "", "type": "format",
                       "detail": "`## 카드 N` 형식의 카드를 찾지 못했습니다.", "route_to": "writer", "source": "code"})
    return issues


# ---------------------------------------------------------------- HTML 조립
def facts_html(facts: list[dict]) -> str:
    if not facts:
        return "<p>자료 없음</p>"
    rows = []
    for f in facts:
        date = f["published"] if f.get("published") else "발행일 미확인"
        kind = {"modified": "수정일", "entry": "항목 날짜(본문 추정)"}.get(f.get("date_kind"), "발행일" if f.get("published") else "")
        official = {True: '<span class="tag ok">공식 도메인</span>', False: '<span class="tag out">공식 도메인 아님</span>'}.get(f.get("official"), "")
        rows.append(
            f'<div class="fact"><span class="tag">{esc(f["id"])}</span>{official}<p>{esc(f["claim"])}</p>'
            f'<div class="quote">{esc(f["quote"])}</div>'
            f'<div class="meta"><a href="{esc(f["source_url"])}" rel="noopener noreferrer">{esc(f["source_title"] or f["source_url"])}</a>'
            f' · {esc(kind)} {esc(date)}</div></div>'
        )
    return "\n".join(rows)


def review_html(state: dict) -> str:
    facts = state["facts"]
    rejected = state["rejected_facts"]
    verdicts = state["verdicts"]
    last = verdicts[-1] if verdicts else None
    parts = [
        f"<p>사실 기록 시도 {len(facts) + len(rejected)}건 중 원문 인용 검증을 통과해 쓰인 사실은 <strong>{len(facts)}건</strong>, "
        f"검증 실패로 제외된 시도는 {len(rejected)}건입니다. 초안 재작업은 {state['rework_count']}회 했습니다.</p>"
    ]
    if last:
        label = "통과" if last["verdict"] == "pass" else "반려가 남아 있음(사람이 확인 후 승인)"
        parts.append(f"<p>최종 검수 판정: <strong>{esc(label)}</strong> (검수 {len(verdicts)}회)</p>")
        if last["issues"]:
            parts.append("<ul>" + "".join(
                f"<li><span class=\"tag out\">{esc(i.get('type'))}</span> {esc(i.get('where'))}: {esc(i.get('detail'))}</li>"
                for i in last["issues"]) + "</ul>")
    if rejected:
        parts.append("<p>제외된 시도(원문에서 확인되지 않아 쓰지 않음):</p><ul>" + "".join(
            f"<li>{esc(r['claim'][:80])} — {esc(r['reason'][:80])}</li>" for r in rejected[:8]) + "</ul>")
    return "\n".join(parts)


def sources_html(facts: list[dict]) -> str:
    if not facts:
        return "<p>자료 없음</p>"
    return "<ol>" + "".join(
        f'<li id="src-{esc(f["id"])}"><span class="tag">{esc(f["id"])}</span>'
        f'<a href="{esc(f["source_url"])}" rel="noopener noreferrer">{esc(f["source_title"] or f["source_url"])}</a>'
        f' · {esc(f["published"] or "발행일 미확인")} · 확인일 {esc(f["retrieved"])}</li>'
        for f in facts) + "</ol>"


def paragraphs_html(text: str, css: str = "angle") -> str:
    if not text.strip():
        return "<p>자료 없음</p>"
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    return "\n".join(f'<div class="{css}">{link_refs(esc(b)).replace(chr(10), "<br>")}</div>' for b in blocks)


def cards_html(cards: list[dict]) -> str:
    if not cards:
        return "<p>자료 없음</p>"
    return "\n".join(
        f'<div class="card"><span class="tag">카드 {c["n"]}</span><strong>{link_refs(esc(c["title"]))}</strong>'
        f'<p>{link_refs(esc(c["body"])).replace(chr(10), "<br>")}</p></div>' for c in cards)


def cautions_html(state: dict, parsed: dict) -> str:
    items = []
    undated = [f["id"] for f in state["facts"] if not f.get("published")]
    if undated:
        items.append(f"발행일을 확인하지 못한 사실: {', '.join(undated)}")
    unofficial = [f["id"] for f in state["facts"] if f.get("official") is False]
    if unofficial:
        items.append(f"공식 도메인이 아닌 출처의 사실: {', '.join(unofficial)}")
    verdicts = state["verdicts"]
    if verdicts and verdicts[-1]["issues"]:
        items.append(f"검수에서 해결되지 않은 지적 {len(verdicts[-1]['issues'])}건이 있습니다(검수 결과 참고).")
    if parsed.get("skipped"):
        items.append("작가가 근거 부족으로 쓰지 못한 내용: " + parsed["skipped"].replace("\n", " ")[:300])
    if not items:
        return "<p>특별히 표시할 주의 사항이 없습니다.</p>"
    return "<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"


def summary_text(state: dict, parsed: dict) -> str:
    sources = len({f["source_url"] for f in state["facts"]})
    selection = parsed.get("selection", "").strip().splitlines()
    chosen = selection[0].strip("-* ").strip() if selection else "미정"
    # 작가가 "선택한 각도: ..." 형태로 쓰면 아래 문장의 라벨과 겹치므로 선행 라벨을 뗀다.
    chosen = re.sub(r"^\**선택한 각도\**\s*[:：]\s*\**", "", chosen).strip() or "미정"
    return f"{state['topic']}: 출처 {sources}곳에서 검증된 사실 {len(state['facts'])}개를 모았습니다. 선택한 각도: {chosen}"


def render_briefing(state: dict, template_path: Path = TEMPLATE_PATH) -> str:
    template = template_path.read_text(encoding="utf-8")
    parsed = parse_draft(state["draft"])
    values = {
        "TITLE": esc(f"{state['topic']} 브리핑"),
        "SUMMARY": link_refs(esc(summary_text(state, parsed))),
        "CHECKED_DATE": esc(state["today"]),
        "FACTS_HTML": facts_html(state["facts"]),
        "REVIEW_HTML": review_html(state),
        "ANGLES_HTML": paragraphs_html(parsed["angles"], "angle"),
        "CARDS_HTML": cards_html(parsed["card_list"]),
        "CAUTIONS_HTML": cautions_html(state, parsed),
        "SOURCES_HTML": sources_html(state["facts"]),
    }
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    return out
