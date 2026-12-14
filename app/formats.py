"""숏폼 대본과 블로그 초안: 초안에서 읽어 내고, 코드가 먼저 검사하고, 붙여 넣을 최종 글을 만든다.

- 카드뉴스·플랫폼 글과 같은 원칙이다. 사실 문장에는 근거 사실 ID(`[f1]`)가 붙고, 링크는 작가가 쓰지 않으며
  코드가 사실 목록의 출처로 만든다. 길이 한도는 코드가 정확한 숫자로 알려 준다.
- 요청한 형식(state["formats"])만 검사하고 조립한다. 요청하지 않은 형식이 초안에 있어도 무시한다.
"""
from __future__ import annotations

import re

from .render import FACT_REF, URL_RE, strip_refs

FORMAT_LABELS = {"short": "숏폼 대본", "blog": "블로그 초안"}
SHORT_SCENES = (4, 6)
SHORT_CHARS = (180, 360)   # 목표 250~300자(약 45초). 코드는 이 범위를 허용한다.
SHORT_CHARS_PER_SEC = 6.5  # 숏폼 말속도 가정: 초당 6.5자
BLOG_SECTIONS = (3, 5)     # 목표는 3~4개
BLOG_CHARS = (900, 3200)  # 목표 약 2,000자. 사실이 5개 안팎이면 모델이 1,200자도 채우기 어려워 하한을 낮췄다
# 사실보다 강한 표현. 모델 검수는 수식어를 놓치기 쉬워서 단어 목록은 코드가 먼저 막는다(긴 글일수록 끼어들기 쉽다).
HYPE_WORDS = ("혁신", "완벽", "파격", "획기적", "압도적", "최초", "극대화", "눈에 띄게", "대폭")


def hype_found(text: str) -> list[str]:
    return [w for w in HYPE_WORDS if w in text]


# ---------------------------------------------------------------- 숏폼 대본
def parse_short(text: str) -> dict:
    title = re.search(r"^[ \t]*제목\s*[:：]\s*(.+)$", text, re.MULTILINE)
    scenes = []
    blocks = re.split(r"^##\s*장면\s*(\d+)\s*$", text, flags=re.MULTILINE)
    for i in range(1, len(blocks) - 1, 2):
        block = blocks[i + 1]
        line = re.search(r"대사\s*[:：]\s*(.+?)(?=^[ \t]*화면\s*[:：]|\Z)", block, re.DOTALL | re.MULTILINE)
        screen = re.search(r"^[ \t]*화면\s*[:：]\s*(.+)$", block, re.DOTALL | re.MULTILINE)
        scenes.append({"n": int(blocks[i]), "line": line.group(1).strip() if line else "",
                       "screen": screen.group(1).strip() if screen else ""})
    return {"title": title.group(1).strip() if title else "", "scenes": scenes}


def short_final(parsed: dict) -> dict:
    scenes = parsed["scenes"]
    lines = [strip_refs(s["line"]) for s in scenes]
    chars = sum(len(re.sub(r"\s+", " ", line)) for line in lines)
    script = [f"제목: {parsed['title']}", ""] if parsed["title"] else []
    for scene, line in zip(scenes, lines):
        script += [f"[장면 {scene['n']}]", f"대사: {line}"] + ([f"화면: {strip_refs(scene['screen'])}"] if scene["screen"] else []) + [""]
    return {"title": parsed["title"], "text": "\n".join(script).strip(), "chars": chars,
            "seconds": round(chars / SHORT_CHARS_PER_SEC), "scenes": len(scenes)}


def short_issues(parsed: dict, by_id: dict, missing_date_route: str, add) -> None:
    where = "숏폼 대본"
    scenes = parsed["scenes"]
    if not scenes:
        add(where, "", "format", "`# 숏폼 대본` 아래에 `## 장면 N` 블록이 없습니다. `제목:`과 장면별 `대사:`·`화면:`을 쓰세요.")
        return
    if not parsed["title"]:
        add(where, "", "format", "`제목:` 줄이 없습니다.")
    if not SHORT_SCENES[0] <= len(scenes) <= SHORT_SCENES[1]:
        add(where, f"장면 {len(scenes)}개", "format", f"장면은 {SHORT_SCENES[0]}~{SHORT_SCENES[1]}개여야 합니다.")
    for index, scene in enumerate(scenes):
        label = f"숏폼 장면 {scene['n']}"
        if not scene["line"]:
            add(label, "", "format", "`대사:` 줄이 없습니다.")
            continue
        ids = FACT_REF.findall(scene["line"])
        if 0 < index < len(scenes) - 1 and not ids:
            add(label, scene["line"], "no_basis", "사실을 말하는 중간 장면의 대사에 근거 사실 ID(`[f1]`)가 없습니다.")
        for fid in dict.fromkeys(ids):
            if fid not in by_id:
                add(label, f"[{fid}]", "no_basis", f"사실 목록에 없는 근거 ID {fid}를 썼습니다.")
            elif not by_id[fid].get("published"):
                add(label, f"[{fid}]", "missing_date", f"{fid}의 출처에서 날짜를 확인하지 못했습니다. 다른 사실로 바꾸거나 문장을 삭제하세요.", missing_date_route)
        words = hype_found(scene["line"])
        if words:
            add(label, scene["line"], "overclaim", f"사실보다 강한 표현({', '.join(words)})을 뺐습니다. 근거 문장에 있는 표현만 쓰세요.")
        if URL_RE.search(scene["line"] + " " + scene["screen"]):
            add(label, scene["line"], "format", "대본에는 링크를 쓰지 마세요. 출처는 코드가 따로 보여 줍니다.")
    chars = short_final(parsed)["chars"]
    if not SHORT_CHARS[0] <= chars <= SHORT_CHARS[1]:
        direction = f"{SHORT_CHARS[0] - chars}자 이상 늘리세요" if chars < SHORT_CHARS[0] else f"{chars - SHORT_CHARS[1]}자 이상 줄이세요"
        add(where, "", "format", f"대사 전체가 {chars}자입니다(허용 {SHORT_CHARS[0]}~{SHORT_CHARS[1]}자, 목표 250~300자). {direction}.")


# ---------------------------------------------------------------- 블로그 초안
def parse_blog(text: str) -> dict:
    title = re.search(r"^[ \t]*제목\s*[:：]\s*(.+)$", text, re.MULTILINE)
    intro = outro = ""
    sections: list[dict] = []
    parts = re.split(r"^##\s*(.+?)\s*$", text, flags=re.MULTILINE)
    for i in range(1, len(parts) - 1, 2):
        heading, body = parts[i].strip(), parts[i + 1].strip()
        if heading.startswith("도입"):
            intro = body
        elif heading.startswith("마무리"):
            outro = body
        else:
            sections.append({"heading": heading, "body": body})
    return {"title": title.group(1).strip() if title else "", "intro": intro, "sections": sections, "outro": outro}


def blog_final(parsed: dict, facts: list[dict]) -> dict:
    """근거 ID를 각주 번호로 바꾸고 글 끝에 출처 목록을 코드가 붙인다. 번호는 출처(URL)가 처음 나온 순서다.
    같은 페이지를 가리키는 사실은 같은 번호를 받는다."""
    by_id = {f["id"]: f for f in facts}
    order: list[str] = []  # 출처 URL 순서
    first_fact: dict[str, dict] = {}

    def number(match: re.Match) -> str:
        fact = by_id.get(match.group(1))
        if not fact:
            return ""
        url = fact["source_url"]
        if url not in order:
            order.append(url)
            first_fact[url] = fact
        return f"[{order.index(url) + 1}]"

    def convert(text: str) -> str:
        return re.sub(r"[ \t]*\[(f\d+)\]", number, text).strip()

    pieces = []
    if parsed["title"]:
        pieces.append(f"# {parsed['title']}")
    if parsed["intro"]:
        pieces.append(convert(parsed["intro"]))
    for section in parsed["sections"]:
        pieces.append(f"## {section['heading']}\n\n{convert(section['body'])}")
    if parsed["outro"]:
        pieces.append(f"## 마무리\n\n{convert(parsed['outro'])}")
    notes = []
    for n, url in enumerate(order, 1):
        f = first_fact[url]
        notes.append(f"{n}. [{f['source_title'] or f['source_url']}]({f['source_url']}) · {f.get('published') or '발행일 미확인'}")
    if notes:
        pieces.append("---\n\n**출처**\n\n" + "\n".join(notes))
    body_text = " ".join([parsed["intro"], *[s["body"] for s in parsed["sections"]], parsed["outro"]])
    chars = len(re.sub(r"\s+", " ", strip_refs(FACT_REF.sub("", body_text))).strip())
    return {"title": parsed["title"], "markdown": "\n\n".join(pieces), "chars": chars,
            "sections": len(parsed["sections"]), "sources": len(order)}


def blog_issues(parsed: dict, facts: list[dict], by_id: dict, missing_date_route: str, add) -> None:
    where = "블로그 초안"
    if not (parsed["sections"] or parsed["intro"] or parsed["outro"]):
        add(where, "", "format", "`# 블로그 초안` 아래에 `제목:`, `## 도입`, 소제목 `## …`, `## 마무리`를 쓰세요.")
        return
    if not parsed["title"]:
        add(where, "", "format", "`제목:` 줄이 없습니다.")
    if not parsed["intro"]:
        add(where, "", "format", "`## 도입`이 없거나 비어 있습니다.")
    if not parsed["outro"]:
        add(where, "", "format", "`## 마무리`가 없거나 비어 있습니다.")
    count = len(parsed["sections"])
    if not BLOG_SECTIONS[0] <= count <= BLOG_SECTIONS[1]:
        add(where, f"소제목 {count}개", "format", f"본문 소제목은 {BLOG_SECTIONS[0]}~{BLOG_SECTIONS[1]}개여야 합니다(목표 3~4개).")
    parts = [("도입", parsed["intro"]), *[(s["heading"], s["body"]) for s in parsed["sections"]], ("마무리", parsed["outro"])]
    for index, (name, body) in enumerate(parts):
        label = f"블로그 {name}"
        ids = FACT_REF.findall(body)
        if 0 < index < len(parts) - 1 and body and not ids:
            add(label, body, "no_basis", "본문 소제목에 근거 사실 ID(`[f1]`)가 하나도 없습니다.")
        for fid in dict.fromkeys(ids):
            if fid not in by_id:
                add(label, f"[{fid}]", "no_basis", f"사실 목록에 없는 근거 ID {fid}를 썼습니다.")
            elif not by_id[fid].get("published"):
                add(label, f"[{fid}]", "missing_date", f"{fid}의 출처에서 날짜를 확인하지 못했습니다. 다른 사실로 바꾸거나 문장을 삭제하세요.", missing_date_route)
        words = hype_found(body)
        if words:
            add(label, body, "overclaim", f"사실보다 강한 표현({', '.join(words)})이 있습니다. 근거 문장에 있는 표현으로 바꾸거나 빼세요.")
        if URL_RE.search(body):
            add(label, body, "format", "본문에 링크를 쓰지 마세요. 출처 목록과 각주 번호는 코드가 만듭니다.")
    chars = blog_final(parsed, facts)["chars"]
    if not BLOG_CHARS[0] <= chars <= BLOG_CHARS[1]:
        direction = f"{BLOG_CHARS[0] - chars}자 이상 늘리세요" if chars < BLOG_CHARS[0] else f"{chars - BLOG_CHARS[1]}자 이상 줄이세요"
        add(where, "", "format", f"본문이 {chars}자입니다(허용 {BLOG_CHARS[0]:,}~{BLOG_CHARS[1]:,}자, 목표 약 2,000자). {direction}.")


# ---------------------------------------------------------------- 화면용 상태
def format_status(state: dict) -> list[dict]:
    """요청한 형식별 진행 상태와 붙여 넣을 글. 앱 화면이 보여 준다."""
    from .render import parse_draft  # 순환 가져오기를 피하려고 여기서 가져온다
    formats = [f for f in ("short", "blog") if f in (state.get("formats") or [])]
    if not formats:
        return []
    drafted = bool(state.get("draft"))
    parsed = parse_draft(state["draft"]) if drafted else None
    out = []
    for key in formats:
        item = {"key": key, "label": FORMAT_LABELS[key], "state": "pending", "summary": "", "text": ""}
        if drafted:
            if key == "short" and parsed["short_script"]["scenes"]:
                final = short_final(parsed["short_script"])
                item.update(state="ready", text=final["text"], summary=f"장면 {final['scenes']}개 · 대사 {final['chars']:,}자 · 약 {final['seconds']}초")
            elif key == "blog" and (parsed["blog_draft"]["sections"] or parsed["blog_draft"]["intro"]):
                final = blog_final(parsed["blog_draft"], state["facts"])
                item.update(state="ready", text=final["markdown"], summary=f"소제목 {final['sections']}개 · 본문 {final['chars']:,}자 · 출처 {final['sources']}곳")
            else:
                item.update(state="missing", summary="초안에 이 형식이 없습니다. 재작업이나 다시 실행이 필요합니다.")
        out.append(item)
    return out


PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
body{{margin:0;font:15px/1.7 system-ui,"Malgun Gothic",sans-serif;background:#FBF7EC;color:#26231C}}
main{{max-width:760px;margin:0 auto;padding:28px 20px}}
h1{{font-size:22px;margin:0 0 4px}} .meta{{color:#6b665a;font-size:13px;margin:0 0 14px}}
.bar{{display:flex;gap:10px;align-items:center;margin:0 0 10px}}
button{{font:inherit;padding:8px 16px;border-radius:6px;border:none;background:#46698d;color:#fff;cursor:pointer;box-shadow:3px 3px 0 #cfd8e2}}
textarea{{width:100%;box-sizing:border-box;min-height:{rows}px;font:inherit;line-height:1.75;border:1.5px solid #ddd5c0;border-radius:8px;padding:14px;background:#fff;color:inherit;resize:vertical}}
#s{{font-size:13px;color:#3b6d11}}
</style></head><body><main>
<h1>{heading}</h1><p class="meta">{topic} · {summary}</p>
<div class="bar"><button id="c" type="button">복사</button><span id="s" role="status"></span></div>
<textarea id="t" readonly>{text}</textarea>
<p class="meta">근거 ID는 뺐습니다.{extra}</p>
</main><script>
(function(){{var b=document.getElementById("c"),t=document.getElementById("t"),s=document.getElementById("s");
function done(){{s.textContent="복사했습니다.";}}
function fb(){{t.focus();t.select();try{{document.execCommand("copy")&&done();}}catch(e){{s.textContent="복사하지 못했습니다. 글을 직접 선택해 복사하세요.";}}}}
b.addEventListener("click",function(){{if(navigator.clipboard&&navigator.clipboard.writeText){{navigator.clipboard.writeText(t.value).then(done,fb);}}else{{fb();}}}});}})();
</script></body></html>
"""


def render_format_page(kind: str, state: dict) -> str | None:
    """숏폼 대본·블로그 초안을 따로 열어 복사하는 페이지. 요청하지 않았거나 아직 없으면 None."""
    import html
    item = next((i for i in format_status(state) if i["key"] == kind and i["state"] == "ready"), None)
    if not item:
        return None
    extra = " 각주 번호와 출처 목록은 코드가 근거 사실에서 만들었습니다." if kind == "blog" else ""
    return PAGE.format(title=html.escape(f"{state['topic']} {item['label']}"), heading=html.escape(item["label"]),
                       topic=html.escape(state["topic"]), summary=html.escape(item["summary"]), text=html.escape(item["text"]),
                       rows=360 if kind == "blog" else 300, extra=extra)


# ---------------------------------------------------------------- 공통 진입점
def format_issues(parsed: dict, facts: list[dict], by_id: dict, missing_date_route: str, formats) -> list[dict]:
    issues: list[dict] = []

    def add(where, sentence, kind, detail, route="writer"):
        issues.append({"where": where, "sentence": sentence[:80], "type": kind, "detail": detail, "route_to": route, "source": "code"})

    if "short" in formats:
        short_issues(parsed["short_script"], by_id, missing_date_route, add)
    if "blog" in formats:
        blog_issues(parsed["blog_draft"], facts, by_id, missing_date_route, add)
    return issues
