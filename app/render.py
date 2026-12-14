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
SECTION_KEYS = {"angles": "각도", "selection": "선택한 각도", "cards": "카드뉴스", "posts": "플랫폼", "skipped": "쓰지 못한",
                "short": "숏폼", "blog": "블로그"}
PLATFORMS = [("instagram", "Instagram"), ("facebook", "Facebook"), ("threads", "Threads"), ("x", "X")]
POST_LIMITS = {"instagram": 2200, "facebook": 3000, "threads": 500, "x": 280}  # 각 플랫폼의 글자 수 한도(X는 가중치 기준)
HASHTAG_RANGE = (3, 30)  # 인스타그램 해시태그 수(플랫폼 상한 30)
URL_RE = re.compile(r"https?://[^\s)>\]]+")
REFS_RE = re.compile(r"(?:\s*\[f\d+\])+")
HYPE_WORDS = ("혁신", "완벽", "파격", "획기적", "압도적", "최초", "극대화", "눈에 띄게", "대폭")  # 근거 문장에 없는 과장 표현
FOREIGN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")  # 일본어 가나, 한자(중국어 포함)
HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""), quote=True)


def link_refs(escaped_text: str) -> str:
    """이스케이프된 텍스트의 [f3]를 출처 목록으로 이어지는 작은 위첨자 링크(f3)로 바꾼다. 본문 줄글을 방해하지 않게 하려는 것이다."""
    return FACT_REF.sub(lambda m: f'<sup class="ref"><a href="#src-{m.group(1)}" title="근거 {m.group(1)}의 출처로 이동">{m.group(1)}</a></sup>', escaped_text)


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
        highlight = re.search(r"^[ \t]*강조\s*[:：]\s*(.+)$", block, re.MULTILINE)
        body = re.search(r"본문\s*[:：]\s*(.+)", block, re.DOTALL)
        body_text = (body.group(1).strip() if body else block.strip())
        body_text = re.sub(r"^[ \t]*강조\s*[:：].*$", "", body_text, flags=re.MULTILINE).strip()  # 강조 줄이 본문 뒤에 와도 본문에 섞지 않는다
        cards.append({
            "n": number,
            "title": title.group(1).strip() if title else "",
            "highlight": highlight.group(1).strip().strip("'\"“”‘’") if highlight else "",
            "body": body_text,
        })
    sections["card_list"] = cards
    sections["post_map"] = parse_posts(sections["posts"])
    from .formats import parse_blog, parse_short  # formats가 render를 가져오므로 순환을 피하려고 여기서 가져온다
    sections["short_script"] = parse_short(sections["short"])
    sections["blog_draft"] = parse_blog(sections["blog"])
    return sections


def parse_posts(text: str) -> dict:
    """`## Instagram` 같은 블록으로 나뉜 플랫폼 글을 {플랫폼: {"text", "hashtags"}}로 읽는다."""
    posts: dict[str, dict] = {}
    blocks = re.split(r"^##\s*(Instagram|Facebook|Threads|X|Twitter)\s*$", text, flags=re.MULTILINE | re.IGNORECASE)
    for i in range(1, len(blocks) - 1, 2):
        key = blocks[i].lower()
        key = "x" if key == "twitter" else key
        block = blocks[i + 1].strip()
        hashtags: list[str] = []
        if key == "instagram":
            caption = re.search(r"캡션\s*[:：]\s*(.+?)(?=^[ \t]*해시태그\s*[:：]|\Z)", block, re.DOTALL | re.MULTILINE)
            tags = re.search(r"^[ \t]*해시태그\s*[:：]\s*(.+)$", block, re.MULTILINE)
            body = caption.group(1).strip() if caption else block
            hashtags = re.findall(r"#[^\s#]+", tags.group(1)) if tags else []
        else:
            found = re.search(r"본문\s*[:：]\s*(.+)", block, re.DOTALL)
            body = (found.group(1) if found else block).strip()
        posts[key] = {"text": body, "hashtags": hashtags}
    return posts


def strip_refs(text: str) -> str:
    """복사해 쓰는 글에서는 근거 사실 ID(`[f1]`)를 뺀다. ID는 검수용 표시다."""
    return REFS_RE.sub("", text).strip()


def x_weight(text: str) -> int:
    """X의 글자 수 규칙: 한글·한자·이모지는 2, 라틴 문자는 1, 링크는 길이와 상관없이 23으로 센다. 한도는 280."""
    weight = 0
    for ch in URL_RE.sub("x" * 23, text):
        o = ord(ch)
        weight += 1 if (o <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247) else 2
    return weight


def primary_source(parsed: dict, facts: list[dict]) -> str:
    """플랫폼 글에 붙일 출처 링크: 카드와 글에서 가장 많이 근거로 쓰인 사실의 출처 URL. 코드가 고르므로 작가가 링크를 지어낼 수 없다."""
    by_id = {f["id"]: f for f in facts}
    counts: dict[str, int] = {}
    texts = [c["title"] + " " + c["body"] for c in parsed["card_list"]] + [p["text"] for p in parsed["post_map"].values()]
    for text in texts:
        for fid in FACT_REF.findall(text):
            if fid in by_id:
                url = by_id[fid]["source_url"]
                counts[url] = counts.get(url, 0) + 1
    if counts:
        return max(counts, key=lambda u: counts[u])
    return facts[0]["source_url"] if facts else ""


def final_posts(parsed: dict, facts: list[dict]) -> dict[str, dict]:
    """붙여 넣을 최종 글. 근거 ID를 빼고 해시태그와 출처 링크를 코드가 붙인다. 길이는 플랫폼 규칙으로 센다."""
    url = primary_source(parsed, facts)
    out: dict[str, dict] = {}
    for key, _label in PLATFORMS:
        post = parsed["post_map"].get(key)
        if not post:
            continue
        body = strip_refs(post["text"])
        if key == "instagram":
            text = body + ("\n\n" + " ".join(post["hashtags"]) if post["hashtags"] else "")
        elif key == "x":
            text = body + (" " + url if url else "")
        else:
            text = body + ("\n\n" + url if url else "")
        size = x_weight(text) if key == "x" else len(text)
        out[key] = {"text": text, "size": size, "limit": POST_LIMITS[key], "hashtags": len(post["hashtags"]), "url": url}
    return out


def hype_found(text: str) -> list[str]:
    return [w for w in HYPE_WORDS if w in text]


def angle_items(text: str) -> list[dict]:
    """`# 각도 3가지`에서 각도 이름과 한 줄 요약을 읽는다."""
    items = []
    for block in re.split(r"(?m)^\s*(?=\d+[.)]\s)", text):
        name = re.search(r"각도 이름\**\s*[:：]\s*\**(.+)", block)
        line = re.search(r"한 줄 요약\**\s*[:：]\s*\**(.+)", block)
        if name:
            items.append({"name": name.group(1).strip(" *`"), "line": line.group(1).strip(" *`") if line else ""})
        elif re.match(r"\s*\d+[.)]\s", block):  # 라벨 없이 "1. 이름" 한 줄만 쓴 경우
            first = re.sub(r"^\s*\d+[.)]\s*", "", block.strip().splitlines()[0])
            items.append({"name": strip_refs(first).strip(" *`"), "line": ""})
    return items


def chosen_angle(parsed: dict) -> dict | None:
    """작가가 고른 각도를 찾는다. 이름이 선택 이유에 나오거나 "첫 번째·1번"처럼 순번으로 말한 경우만 인정하고, 모호하면 None."""
    items = angle_items(parsed.get("angles", ""))
    selection = parsed.get("selection", "")
    for item in items:
        if item["name"] and item["name"] in selection:
            return item
    ordinals = [("첫 번째", "1번", "각도 1", "1번째"), ("두 번째", "2번", "각도 2", "2번째"), ("세 번째", "3번", "각도 3", "3번째")]
    hits = [i for i, words in enumerate(ordinals) if i < len(items) and any(w in selection for w in words)]
    return items[hits[0]] if len(hits) == 1 else None


def draft_issues(md: str, facts: list[dict], require_posts: bool = True, formats=()) -> list[dict]:
    """코드가 먼저 확인하는 구조·근거 ID 문제. 판정 JSON의 issues와 같은 형식으로 돌려준다."""
    issues: list[dict] = []
    foreign = FOREIGN_RE.search(md)
    if foreign:
        start = max(0, foreign.start() - 15)
        issues.append({"where": "초안 전체", "sentence": md[start: foreign.end() + 15].replace("\n", " "), "type": "format",
                       "detail": "한자·중국어·일본어 글자가 있습니다. 모든 글을 한국어(한글)로 다시 쓰세요.", "route_to": "writer", "source": "code"})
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

    def hype(where: str, text: str) -> None:
        words = hype_found(text)
        if words:
            issues.append({"where": where, "sentence": text[:80], "type": "overclaim", "route_to": "writer", "source": "code",
                           "detail": f"사실보다 강한 표현({', '.join(words)})이 있습니다. 근거 문장에 있는 표현으로 바꾸거나 빼세요."})
    for card in cards:
        hype(f"카드 {card['n']}", card["title"] + " " + card["body"])
    for n, item in enumerate(angle_items(parsed.get("angles", "")), 1):
        hype(f"각도 {n}", item["name"] + " " + item["line"])
    for key, label in PLATFORMS:
        post = parsed["post_map"].get(key)
        if post:
            hype(f"플랫폼 글 {label}", post["text"])
    if require_posts and cards:
        issues.extend(post_issues(parsed, facts, by_id, missing_date_route))
    if formats and cards:
        from .formats import format_issues
        issues.extend(format_issues(parsed, facts, by_id, missing_date_route, formats))
    return issues


def post_issues(parsed: dict, facts: list[dict], by_id: dict, missing_date_route: str) -> list[dict]:
    """플랫폼 글의 구조·근거 ID·링크·길이 문제. 길이는 사람이 세지 않아도 되도록 코드가 정확한 숫자를 알려 준다."""
    issues: list[dict] = []
    posts = parsed["post_map"]
    finals = final_posts(parsed, facts)
    known_urls = {f["source_url"] for f in facts}

    def add(where, sentence, kind, detail, route="writer"):
        issues.append({"where": where, "sentence": sentence[:80], "type": kind, "detail": detail, "route_to": route, "source": "code"})

    for key, label in PLATFORMS:
        where = f"플랫폼 글 {label}"
        post = posts.get(key)
        if not post or not post["text"].strip():
            add(where, "", "format", f"`# 플랫폼 글` 아래에 `## {label}` 블록이 없거나 비어 있습니다.")
            continue
        ids = FACT_REF.findall(post["text"])
        if not ids:
            add(where, post["text"], "no_basis", "사실을 말하는 문장에 근거 사실 ID(`[f1]`)가 없습니다.")
        for fid in dict.fromkeys(ids):
            if fid not in by_id:
                add(where, f"[{fid}]", "no_basis", f"사실 목록에 없는 근거 ID {fid}를 썼습니다.")
            elif not by_id[fid].get("published"):
                add(where, f"[{fid}]", "missing_date", f"{fid}의 출처에서 날짜를 확인하지 못했습니다. 다른 사실로 바꾸거나 문장을 삭제하세요.", missing_date_route)
        for url in URL_RE.findall(post["text"]):
            if url.rstrip(".,") not in known_urls:
                add(where, url, "no_basis", "사실 목록에 없는 링크입니다. 링크는 쓰지 마세요. 출처 링크는 코드가 붙입니다.")
        final = finals.get(key)
        if final and final["size"] > final["limit"]:
            unit = "가중 글자 수(한글 2, 링크 23)" if key == "x" else "글자 수"
            add(where, post["text"], "format", f"{label} 글이 한도를 넘었습니다. 출처 링크와 해시태그까지 합쳐 {unit} {final['size']} > {final['limit']}. "
                f"{final['size'] - final['limit']} 이상 줄이세요.")
        if key == "instagram" and not HASHTAG_RANGE[0] <= len(post["hashtags"]) <= HASHTAG_RANGE[1]:
            add(where, " ".join(post["hashtags"]), "format",
                f"해시태그가 {len(post['hashtags'])}개입니다. `해시태그:` 줄에 {HASHTAG_RANGE[0]}~{HASHTAG_RANGE[1]}개를 쓰세요(권장 10~20개).")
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
    groups: dict[tuple, list[dict]] = {}
    for f in facts:  # 같은 페이지·같은 날짜의 사실은 한 줄로 묶는다. 사실 ID 링크(#src-f2)는 모두 살린다.
        groups.setdefault((f["source_url"], f["published"], f["retrieved"]), []).append(f)
    rows = []
    for (url, published, retrieved), members in groups.items():
        anchors = "".join(f'<span id="src-{esc(m["id"])}"></span>' for m in members)
        tags = "".join(f'<span class="tag">{esc(m["id"])}</span>' for m in members)
        rows.append(f'<li>{anchors}{tags}<a href="{esc(url)}" rel="noopener noreferrer">{esc(members[0]["source_title"] or url)}</a>'
                    f' · {esc(published or "발행일 미확인")} · 확인일 {esc(retrieved)}</li>')
    return "<ol>" + "".join(rows) + "</ol>"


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
    skipped = parsed.get("skipped", "").strip()
    if skipped and not re.match(r"^[-*\s]*(해당\s*)?(없음|없습니다)", skipped):
        items.append("작가가 근거 부족으로 쓰지 못한 내용: " + skipped.replace("\n", " ")[:300])
    if not items:
        return "<p>특별히 표시할 주의 사항이 없습니다.</p>"
    return "<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"


def summary_text(state: dict, parsed: dict) -> str:
    sources = len({f["source_url"] for f in state["facts"]})
    head = f"{state['topic']}: 출처 {sources}곳에서 검증된 사실 {len(state['facts'])}개를 모았습니다."
    angle = chosen_angle(parsed)
    if not angle:
        return head  # 선택 이유 문장은 작가의 설명이라 요약에 쓰지 않는다
    return f"{head} 선택한 각도: {angle['name']}" + (f" — {angle['line']}" if angle["line"] else "")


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
