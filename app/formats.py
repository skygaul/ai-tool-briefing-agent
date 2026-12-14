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
BLOG_SECTIONS = (3, 4)     # 템플릿은 소제목 3개
BLOG_FAQ = (2, 3)
BLOG_TAGS = (5, 10)
BLOG_CHARS = (900, 3500)  # 목표 약 2,000자. 사실이 5개 안팎이면 모델이 1,200자도 채우기 어려워 하한을 낮췄다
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


# ---------------------------------------------------------------- 블로그 초안 (네이버 블로그 템플릿)
BOLD_RE = re.compile(r"\*\*[^*\n]+\*\*")
SEP = "--------------------------------------------------"
EDITOR_HINT = "(※ 스마트에디터 상단 문단 도구에서 '소제목' 선택)"
INTRO_FILLER = ("안녕하세요", "알아보겠습니다", "살펴보겠습니다", "알아보도록", "소개해 드리겠습니다", "정리해 드리겠습니다", "정리해 보겠습니다")
EXPERIENCE_WORDS = ("직접 써", "써보니", "써 보니", "사용해보니", "사용해 보니", "제가 ", "저는 ", "후기", "직접 확인해")


def parse_blog(text: str) -> dict:
    title = re.search(r"^[ \t]*제목\s*[:：]\s*(.+)$", text, re.MULTILINE)
    out = {"title": title.group(1).strip() if title else "", "intro": "", "sections": [], "faq": [], "summary": [], "tags": [], "outro": ""}
    parts = re.split(r"^##\s*(.+?)\s*$", text, flags=re.MULTILINE)
    for i in range(1, len(parts) - 1, 2):
        heading, body = parts[i].strip(), parts[i + 1].strip()
        if heading.startswith(("서두", "도입")):
            out["intro"] = body
        elif "자주 묻는" in heading or heading.upper().startswith("FAQ"):
            blocks = re.split(r"^[ \t]*Q\d*[.)]\s*", body, flags=re.MULTILINE)
            for block in blocks[1:]:
                q, _, a = block.partition("\n")
                a = re.sub(r"^[ \t]*A[.:]\s*", "", a.strip())
                out["faq"].append({"q": q.strip(), "a": a.strip()})
        elif "요약" in heading:
            out["summary"] = [m.strip() for m in re.findall(r"^[ \t]*\d+[.)]\s*(.+)$", body, flags=re.MULTILINE)]
        elif heading.startswith(("태그", "추천 태그")):
            out["tags"] = re.findall(r"#[^\s#]+", body)
        elif heading.startswith("마무리"):
            out["outro"] = body
        else:
            out["sections"].append({"heading": re.sub(r"^\d+[.)]\s*", "", heading), "body": body})
    return out


def _all_text(parsed: dict) -> str:
    faq = " ".join(f"{f['q']} {f['a']}" for f in parsed["faq"])
    return " ".join([parsed["intro"], *[s["body"] for s in parsed["sections"]], faq, " ".join(parsed["summary"]), parsed["outro"]])


def blog_final(parsed: dict, facts: list[dict], today: str = "") -> dict:
    """네이버 스마트에디터에 옮겨 붙일 최종 글. 근거 ID는 빼고, 사진 자리·출처·확인일·공감 문구는 코드가 붙인다.
    출처는 글에서 처음 쓰인 순서로 URL 기준으로 모은다(같은 페이지를 가리키는 사실은 한 줄)."""
    by_id = {f["id"]: f for f in facts}
    order: list[str] = []
    first_fact: dict[str, dict] = {}
    for fid in FACT_REF.findall(_all_text(parsed)):
        fact = by_id.get(fid)
        if fact and fact["source_url"] not in order:
            order.append(fact["source_url"])
            first_fact[fact["source_url"]] = fact

    def clean(text: str) -> str:
        return strip_refs(text)

    pieces = ["[대표 썸네일: 1080×1080 텍스트형 JPG 이미지 삽입 후 '대표' 지정]"]
    if parsed["title"]:
        pieces.append(f"[글 제목]\n{parsed['title']}")
    pieces.append(SEP)
    if parsed["intro"]:
        pieces += [clean(parsed["intro"]), SEP]
    for n, section in enumerate(parsed["sections"], 1):
        pieces.append(f"{n}. {section['heading']}\n{EDITOR_HINT}\n\n{clean(section['body'])}\n\n"
                      f"👉 [ 📸 사진 {n} 첨부 위치: {section['heading']} 관련 설명 캡처 (문서너비) ]")
        pieces.append(SEP)
    if parsed["faq"]:
        qa = "\n\n".join(f"Q{n}. {item['q']}\nA. {clean(item['a'])}" for n, item in enumerate(parsed["faq"], 1))
        pieces += [f"자주 묻는 질문 (FAQ)\n{EDITOR_HINT}\n\n{qa}", SEP]
    if parsed["outro"]:
        pieces += [clean(parsed["outro"]), SEP]
    if parsed["summary"]:
        pieces += ["💡 최종 3줄 요약\n" + "\n".join(f"{n}. {clean(line)}" for n, line in enumerate(parsed["summary"], 1)), SEP]
    if order:
        names = ", ".join(first_fact[u]["source_title"] or u for u in order)
        date = ""
        match = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", today or "")
        if match:
            date = f" / 정보 확인일: {int(match.group(1))}년 {int(match.group(2))}월 {int(match.group(3))}일"
        links = "\n".join(f"- {first_fact[u]['source_title'] or u}: {u}" for u in order)
        pieces.append(f"(※ 참고 출처: {names}{date})\n{links}")
        pieces.append(SEP)
    pieces.append("\"함께 보면 좋은 글 BEST 5\"  (← 인용구 스타일 + 글자 크게 + 가운데 정렬)\n"
                  "(※ 발행 후 내 글 URL 3~5개를 붙여넣고 엔터를 쳐서 썸네일 카드로 변환, 텍스트 URL 삭제)\n\n"
                  "도움이 되셨다면 아래 공감(하트)과 댓글을 남겨주세요!")
    if parsed["tags"]:
        pieces.append("[추천 태그]\n" + " ".join(parsed["tags"]))
    body_text = re.sub(r"\s+", " ", strip_refs(_all_text(parsed))).strip()
    return {"title": parsed["title"], "markdown": "\n\n".join(pieces), "chars": len(re.sub(r"\*\*", "", body_text)),
            "sections": len(parsed["sections"]), "sources": len(order)}


def blog_issues(parsed: dict, facts: list[dict], by_id: dict, missing_date_route: str, add) -> None:
    where = "블로그 초안"
    if not (parsed["sections"] or parsed["intro"] or parsed["faq"]):
        add(where, "", "format", "`# 블로그 초안` 아래에 `제목:`, `## 서두`, `## 1. 소제목`…, `## 자주 묻는 질문`, `## 3줄 요약`, `## 태그`를 쓰세요.")
        return
    if not parsed["title"]:
        add(where, "", "format", "`제목:` 줄이 없습니다.")
    elif len(parsed["title"]) > 60:
        add(where, parsed["title"], "format", f"제목이 {len(parsed['title'])}자입니다. 60자 이내로 줄이세요.")
    if not parsed["intro"]:
        add(where, "", "format", "`## 서두`가 없거나 비어 있습니다. 인사말 없이 결론부터 3~5줄로 쓰세요.")
    else:
        if not BOLD_RE.search(parsed["intro"]):
            add("블로그 서두", parsed["intro"], "format", "서두에 핵심 정답 문장을 `**굵게**` 표시하세요.")
        filler = [w for w in INTRO_FILLER if w in parsed["intro"]]
        if filler:
            add("블로그 서두", parsed["intro"], "format", f"서두에 인사·예고 표현({', '.join(filler)})이 있습니다. 인사말 없이 결론부터 쓰세요.")
    count = len(parsed["sections"])
    if not BLOG_SECTIONS[0] <= count <= BLOG_SECTIONS[1]:
        add(where, f"소제목 {count}개", "format", f"본문 소제목은 {BLOG_SECTIONS[0]}~{BLOG_SECTIONS[1]}개여야 합니다(템플릿은 3개).")
    faq = parsed["faq"]
    if not BLOG_FAQ[0] <= len(faq) <= BLOG_FAQ[1]:
        add(where, f"FAQ {len(faq)}개", "format", f"`## 자주 묻는 질문`에 `Q1.`/`A.` 쌍을 {BLOG_FAQ[0]}~{BLOG_FAQ[1]}개 쓰세요.")
    for n, item in enumerate(faq, 1):
        if not item["a"]:
            add(f"블로그 FAQ Q{n}", item["q"], "format", "`A.` 답변이 없습니다.")
        elif not BOLD_RE.search(item["a"]):
            add(f"블로그 FAQ Q{n}", item["a"], "format", "답변의 핵심 한 문장을 `**굵게**` 표시하세요.")
    if len(parsed["summary"]) != 3:
        add("블로그 3줄 요약", f"{len(parsed['summary'])}줄", "format", "`## 3줄 요약`에 `1.`, `2.`, `3.` 세 줄을 쓰세요.")
    if not BLOG_TAGS[0] <= len(parsed["tags"]) <= BLOG_TAGS[1]:
        add("블로그 태그", " ".join(parsed["tags"]), "format", f"`## 태그`에 `#태그`를 {BLOG_TAGS[0]}~{BLOG_TAGS[1]}개 한 줄로 쓰세요(현재 {len(parsed['tags'])}개).")

    parts = [("서두", parsed["intro"], False)]
    parts += [(f"소제목{n}", s["body"], True) for n, s in enumerate(parsed["sections"], 1)]
    parts += [(f"FAQ Q{n}", f["a"], True) for n, f in enumerate(faq, 1)]
    parts += [("3줄 요약", " ".join(parsed["summary"]), False)]
    for name, body, need_ref in parts:
        label = f"블로그 {name}"
        ids = FACT_REF.findall(body)
        if need_ref and body and not ids:
            add(label, body, "no_basis", "사실을 말하는 이 부분에 근거 사실 ID(`[f1]`)가 없습니다.")
        for fid in dict.fromkeys(ids):
            if fid not in by_id:
                add(label, f"[{fid}]", "no_basis", f"사실 목록에 없는 근거 ID {fid}를 썼습니다.")
            elif not by_id[fid].get("published"):
                add(label, f"[{fid}]", "missing_date", f"{fid}의 출처에서 날짜를 확인하지 못했습니다. 다른 사실로 바꾸거나 문장을 삭제하세요.", missing_date_route)
        words = hype_found(body)
        if words:
            add(label, body, "overclaim", f"사실보다 강한 표현({', '.join(words)})이 있습니다. 근거 문장에 있는 표현으로 바꾸거나 빼세요.")
        exp = [w.strip() for w in EXPERIENCE_WORDS if w in body]
        if exp:
            add(label, body, "no_basis", f"직접 써 본 경험을 나타내는 표현({', '.join(exp)})이 있습니다. 경험은 근거 사실이 없으므로 사실 목록의 주의점으로 바꾸세요.")
        if URL_RE.search(body):
            add(label, body, "format", "본문에 링크를 쓰지 마세요. 출처 목록과 확인일은 코드가 만듭니다.")
    chars = blog_final(parsed, facts)["chars"]
    if not BLOG_CHARS[0] <= chars <= BLOG_CHARS[1]:
        direction = f"{BLOG_CHARS[0] - chars}자 이상 늘리세요" if chars < BLOG_CHARS[0] else f"{chars - BLOG_CHARS[1]}자 이상 줄이세요"
        add(where, "", "format", f"본문(서두·소제목·FAQ)이 {chars}자입니다(허용 {BLOG_CHARS[0]:,}~{BLOG_CHARS[1]:,}자, 목표 약 2,000자). {direction}.")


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
                final = blog_final(parsed["blog_draft"], state["facts"], state.get("today", ""))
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
main{{max-width:1520px;margin:0 auto;padding:28px 20px}}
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
    extra = " 사진 자리, 출처 목록과 확인일은 코드가 만들었습니다. 사진과 '함께 보면 좋은 글'은 직접 채우세요." if kind == "blog" else ""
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
