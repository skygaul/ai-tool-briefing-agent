"""웹 편집자(카드뉴스 쪽): 승인된 초안을 카드 이미지 페이지로 조립한다. LLM 없이 템플릿 코드로만 처리한다.

카드의 글(제목·본문)은 작가가 쓴 승인된 초안 그대로이고, 원문 인용·출처·날짜는 사실 레코드에서 코드가 가져온다.
작가가 인용문이나 출처를 이미지에 새로 쓸 수 없게 하려는 것이다. 템플릿은 `briefing-page` 스킬 자산을 쓴다.
"""
from __future__ import annotations

import base64
import hashlib
import urllib.parse
from pathlib import Path

from .config import ROOT
from .render import FACT_REF, PLATFORMS, esc, final_posts, parse_draft, primary_source, strip_refs

CARDNEWS_TEMPLATE = ROOT / ".claude" / "skills" / "briefing-page" / "assets" / "cardnews-template.html"
QUOTE_MAX = 120  # 이미지에 넣을 원문 인용의 최대 글자 수(넘으면 앞부분만 보이고 "원문 일부"로 표시)
BG_DIR = ROOT / "assets" / "card-backgrounds"
BG_SETS = ("net", "wave", "block")  # 연결망·물결·블록. 주제 이름으로 하나를 고르고, 그 세트의 두 장(a, b)을 번갈아 쓴다
DATE_KIND = {"modified": "수정일", "entry": "항목 날짜"}
POST_LABEL = dict(PLATFORMS)


def background_uris(topic: str, directory: Path = BG_DIR) -> dict[str, str]:
    """주제로 배경 세트를 고르고 두 장(a, b)을 데이터 주소로 돌려준다. 파일이 없으면 빈 dict(배경 옵션이 숨겨진다)."""
    name = BG_SETS[int(hashlib.md5(topic.encode("utf-8")).hexdigest(), 16) % len(BG_SETS)]
    out = {}
    for key in "ab":
        path = directory / f"{name}-{key}.svg"
        if not path.is_file():
            return {}
        out[key] = "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return out


def pic_html(n: int, enabled: bool) -> str:
    """카드 번호에 따라 a/b를 번갈아 쓰고, 3번째 카드부터는 좌우를 뒤집어 변형을 늘린다."""
    if not enabled:
        return ""
    flip = " flip" if ((n - 1) // 2) % 2 == 1 else ""
    return f'<div class="pic p{"ab"[(n - 1) % 2]}{flip}"></div><div class="veil"></div>'


def host_of(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower().removeprefix("www.")


def headline_size(title: str, scale: float = 1.0) -> float:
    """제목 길이에 따라 글자 크기를 정한다(카드 너비 1% 단위). 길수록 작게 해서 카드 밖으로 넘치지 않게 한다."""
    n = len(title)
    size = 11 if n <= 10 else 9.6 if n <= 16 else 8.4 if n <= 22 else 7.2 if n <= 30 else 6.2
    return round(size * scale, 2)


def headline_html(title: str, highlight: str) -> str:
    if highlight and highlight in title:
        before, _, after = title.partition(highlight)
        return f"{esc(before)}<em>{esc(highlight)}</em>{esc(after)}"
    return esc(title)


def card_facts(card: dict, by_id: dict) -> list[dict]:
    seen = []
    for fid in FACT_REF.findall(card["title"] + " " + card["body"]):
        if fid in by_id and by_id[fid] not in seen:
            seen.append(by_id[fid])
    return seen


def shorten(text: str, limit: int) -> tuple[str, bool]:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text, False
    return text[:limit].rstrip() + "…", True


def card_specs(state: dict) -> list[dict]:
    """카드마다 이미지에 쓸 값을 모은다. 인용·출처·날짜는 근거 사실에서 가져온다."""
    parsed = parse_draft(state["draft"])
    cards = parsed["card_list"]
    by_id = {f["id"]: f for f in state["facts"]}
    total = len(cards)
    fallback_source = host_of(primary_source(parsed, state["facts"]))  # 근거가 없는 표지에도 대표 출처를 보여 준다
    specs = []
    for index, card in enumerate(cards):
        kind = "cover" if index == 0 else "closing" if index == total - 1 else "fact"
        facts = card_facts(card, by_id)
        first = facts[0] if facts else None
        quote, cut = shorten(first["quote"], QUOTE_MAX) if first else ("", False)
        specs.append({
            "n": index + 1, "total": total, "kind": kind,
            "title": strip_refs(card["title"]), "highlight": card["highlight"],
            "body": strip_refs(card["body"]),
            "quote": quote, "quote_cut": cut,
            "host": host_of(first["source_url"]) if first else "", "fallback_source": fallback_source,
            "source_title": (first.get("source_title") or "") if first else "",
            "date": first["published"] if first and first.get("published") else "",
            "date_kind": DATE_KIND.get(first.get("date_kind"), "발행일") if first else "",
        })
    for i, spec in enumerate(specs):
        spec["next_label"] = {"cover": "다음 장", "fact": "다음 장", "closing": ""}[spec["kind"]] if i + 1 >= len(specs) else kicker(specs[i + 1])
    return specs


def kicker(spec: dict) -> str:
    return {"cover": "표지", "fact": f"FACT {spec['n'] - 1:02d}", "closing": "마무리"}[spec["kind"]]


def top_html(spec: dict, today: str) -> str:
    return (f'<div class="top"><span><b class="handle">@your_handle</b> AI BRIEF · {esc(today)}</span>'
            f'<span class="pg"><i>{spec["n"]:02d}</i>/{spec["total"]:02d}</span></div>')


def card_html(spec: dict, state: dict, with_bg: bool = False) -> str:
    today = state["today"].replace("-", ".")
    head = lambda scale=1.0: (f'<h3 style="font-size:calc(var(--u)*{headline_size(spec["title"], scale)})">'
                              f'{headline_html(spec["title"], spec["highlight"])}</h3>')
    body = f'<p class="clamp clamp3">{esc(spec["body"])}</p>' if spec["body"] else ""
    nxt = f'<span><b>NEXT →</b><strong>{esc(spec["next_label"])}</strong></span>' if spec["next_label"] else "<span></span>"
    if spec["kind"] == "cover":
        source = esc(spec["source_title"] or spec["host"] or spec["fallback_source"])[:60]
        src_line = f'<div class="src"><b>SOURCE</b>{source}</div>' if source else ""
        return (f'<article class="card a" data-kind="cover"><div class="bg"></div>'
                f'{pic_html(spec["n"], with_bg)}<div class="scrim"></div><div class="in">'
                f'{top_html(spec, today)}{src_line}'
                f'<div class="push"><div class="k">{esc(state["today"])}<span>{esc(state["topic"][:40])}</span></div>'
                f'{head()}{body}<div class="ft"><span>밀어서 보기</span>{nxt}</div></div></div></article>')
    if spec["kind"] == "closing":
        return (f'<article class="card a" data-kind="closing"><div class="bg"></div>{pic_html(spec["n"], with_bg)}<div class="scrim" style="opacity:.6"></div><div class="in">'
                f'{top_html(spec, today)}<div class="push"><div class="k">YOUR TURN</div>{head()}{body}'
                '<div class="ft"><span>저장해서 나중에 보기</span><span><strong class="handle">@your_handle</strong> 팔로우</span></div></div></div></article>')
    # 사실 카드: 원문 인용은 이미지에 넣지 않는다(글이 너무 빽빽해짐). 출처·날짜 칩만 남기고, 원문 인용은 브리핑 페이지에 있다.
    chip = ""
    if spec["quote"]:
        chip_date = f' · {esc(spec["date_kind"])} {esc(spec["date"])}' if spec["date"] else ""
        chip = f'<span class="chip"><i></i>{esc(spec["host"])}{chip_date}</span>'
    fbody = f'<p class="clamp clamp7">{esc(spec["body"])}</p><div class="rule"></div>' if spec["body"] else ""
    back = "<span>← 이전</span>"
    return (f'<article class="card a fact" data-kind="fact"><div class="bg"></div>{pic_html(spec["n"], with_bg)}<div class="in">{top_html(spec, today)}'
            f'<div class="push grow" style="margin-top:calc(var(--u)*9)"><div class="k">FACT {spec["n"] - 1:02d}</div>{head(1.0)}{fbody}'
            f'<div style="margin-top:auto">{chip}</div>'
            f'<div class="ft">{back}{nxt}</div></div></div></article>')


def posts_html(parsed: dict, facts: list[dict]) -> tuple[str, str]:
    finals = final_posts(parsed, facts)
    if not finals:
        return '<p class="empty">이 실행에는 플랫폼 글이 없습니다(플랫폼 글 기능이 추가되기 전에 만든 실행).</p>', ""
    blocks = []
    for key, label in PLATFORMS:
        item = finals.get(key)
        if not item:
            blocks.append(f'<section class="post"><header><h3>{esc(label)}</h3></header><p class="empty">이 플랫폼 글은 만들어지지 않았습니다.</p></section>')
            continue
        over = item["size"] > item["limit"]
        unit = "가중 글자 수" if key == "x" else "글자 수"
        extra = f" · 해시태그 {item['hashtags']}개" if key == "instagram" else ""
        count = f'<span class="count{" over" if over else ""}">{unit} {item["size"]:,} / {item["limit"]:,}{extra}</span>'
        rows = max(6, min(18, item["text"].count("\n") + len(item["text"]) // 38 + 2))
        blocks.append(
            f'<section class="post"><header><h3>{esc(label)}</h3>{count}'
            f'<button type="button" data-copy="post-{key}">복사</button></header>'
            f'<textarea id="post-{key}" readonly rows="{rows}">{esc(item["text"])}</textarea></section>')
    url = next(iter(finals.values()))["url"]
    note = ("근거 ID는 뺐고 해시태그와 출처 링크는 코드가 붙였습니다. X는 한글을 2자, 링크를 23자로 셉니다."
            + (f" 출처 링크: {esc(url)}" if url else ""))
    return "\n".join(blocks), note


def render_cardnews(state: dict, template_path: Path = CARDNEWS_TEMPLATE) -> str:
    template = template_path.read_text(encoding="utf-8")
    parsed = parse_draft(state["draft"])
    specs = card_specs(state)
    bgs = background_uris(state["topic"])
    cells = []
    for i, spec in enumerate(specs):
        cells.append(f'<div class="cell">{card_html(spec, state, bool(bgs))}<div class="row"><span>{spec["n"]}/{spec["total"]} · {esc(kicker(spec))}</span>'
                     f'<button type="button" data-card="{i}">PNG 저장</button></div></div>')
    posts, note = posts_html(parsed, state["facts"])
    values = {
        "TITLE": esc(f"{state['topic']} 카드뉴스"),
        "SUBTITLE": esc(f"카드 {len(specs)}장 · 4:5 (1080×1350) · 확인일 {state['today']}"),
        "RUN_ID": esc(state["run_id"]),
        "CARDS_HTML": "\n".join(cells) if cells else '<p class="empty">카드가 없습니다.</p>',
        "POSTS_HTML": posts,
        "POSTS_NOTE": note or "플랫폼별로 붙여 넣을 글입니다.",
        "BG_STYLE": (f'.pic.pa{{background-image:url("{bgs["a"]}")}}.pic.pb{{background-image:url("{bgs["b"]}")}}' if bgs else ""),
        "EXTRA_HTML": "",  # 숏폼 대본·블로그 초안은 별도 창(/format/…)에서 연다
    }
    out = template
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", value)
    return out
