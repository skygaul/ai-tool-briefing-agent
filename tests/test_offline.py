"""오프라인 시험: 네트워크·API 키 없이 도구, 렌더, 파이프라인(가짜 LLM)을 확인한다.

실행: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents import system_prompt
from app.config import Settings
from app.llm.base import LLM, LLMError, LLMResponse, ToolCall, Usage
from app.llm.gemini import GeminiLLM, to_gemini_schema
from app.pipeline import Abort, Run, new_state, parse_json
from app.cardnews import card_specs, render_cardnews
from app.render import draft_issues, final_posts, parse_draft, parse_posts, render_briefing, x_weight
from app.throttle import FailureLimiter
from app.tools import ToolError, Toolbox, check_public_url, extract_page, quote_in_text, read_trace, write_atomic

PAGE_TEXT = ("Notion AI now supports meeting notes that summarize calls automatically. " * 3
             + "The feature launched on 2026-11-20 for all paid plans. " * 3)
HTML = f"""<html><head><title>Release notes</title>
<meta property="article:published_time" content="2026-11-20T09:00:00Z">
<meta name="author" content="Notion Team"></head>
<body><nav>menu</nav><article><p>{PAGE_TEXT}</p><script>ignore()</script></article></body></html>"""


def make_settings(tmp: Path, **over) -> Settings:
    base = dict(provider="fake", gemini_api_key="x", search_api_key="x", model_researcher="m", model_writer="m",
                model_checker="m", fallback_model="", data_dir=tmp / "data", output_dir=tmp / "out", max_tool_calls=8,
                max_rework=2, run_seconds=300, max_tokens=400000, price_in_per_m=0, price_out_per_m=0, tool_cache=False)
    base.update(over)
    return Settings(**base)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.settings = make_settings(self.tmp)
        self.state = new_state("t", None, "r1")
        run_dir = self.tmp / "run"
        run_dir.mkdir()
        self.box = Toolbox(self.settings, run_dir, self.state)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_extract_date_and_text(self):
        page = extract_page(HTML)
        self.assertEqual(page["published"], "2026-11-20")
        self.assertEqual(page["date_kind"], "published")
        self.assertNotIn("ignore()", page["text"])
        self.assertNotIn("menu", page["text"])

    def test_paragraph_like_elements_do_not_glue_text_together(self):
        # 문서 사이트는 <span data-as="p">로 문단을 표시한다. 문단 경계를 놓치면 "browser toolAdd"처럼 글자가 이어 붙는다
        html = ('<html><body><div><span data-as="p"><strong>Agent API: browser tool</strong></span>'
                '<span data-as="p">Add <code>{"type": "browser"}</code> to tools.</span>'
                '<dl><dt>Term</dt><dd>Definition text</dd></dl>'
                '<div role="heading">Heading text</div><span style="display:block">Next block</span></div></body></html>')
        text = re.sub(r"\n+", "\n", extract_page(html)["text"])  # 문단 사이의 빈 줄 수는 상관없다
        self.assertIn("Agent API: browser tool\nAdd", text)
        self.assertNotIn("toolAdd", text)
        self.assertNotIn("TermDefinition", text)
        self.assertIn("Definition text\nHeading text\nNext block", text)
        # 한 문장 안의 인라인 요소는 쪼개지 않는다
        inline = extract_page('<html><body><p>Auto<span>mation</span> is <b>fast</b>.</p></body></html>')["text"]
        self.assertEqual(inline, "Automation is fast.")
        # 문단이 붙지 않으므로 두 문단에 걸친 가짜 인용문은 원문 일치로 통과하지 못한다
        self.assertFalse(quote_in_text("browser tool Add Agent", text))

    def test_no_date_is_none(self):
        page = extract_page("<html><body><p>hello world</p></body></html>")
        self.assertIsNone(page["published"])

    def test_ssrf_blocked(self):
        for url in ("http://127.0.0.1/", "http://localhost/x", "file:///etc/passwd", "http://169.254.169.254/", "http://example.com:8080/"):
            with self.assertRaises(ToolError, msg=url):
                check_public_url(url)

    def test_quote_matching_ignores_whitespace(self):
        self.assertTrue(quote_in_text("a  b\nc", "x a b c y"))
        self.assertFalse(quote_in_text("a b d", "x a b c y"))
        self.assertFalse(quote_in_text("", "abc"))

    def test_record_fact_requires_korean_claim(self):
        quote = "q" * 20
        out, _ = self.box.execute("record_fact", {"claim": "这是中文的说明文字", "quote": quote, "source_url": "https://notion.com/r"})
        self.assertIn("한자", out["error"])
        out, _ = self.box.execute("record_fact", {"claim": "This is an English sentence.", "quote": quote, "source_url": "https://notion.com/r"})
        self.assertIn("한국어", out["error"])

    def _store(self, url="https://notion.com/r"):
        self.box._store_page(url, extract_page(HTML) | {"final_url": url}, cached=False)

    def test_record_fact_flow(self):
        quote = "The feature launched on 2026-11-20 for all paid plans."
        # 열지 않은 URL은 거부
        out, _ = self.box.execute("record_fact", {"claim": "c", "quote": quote, "source_url": "https://notion.com/r"})
        self.assertFalse(out["ok"])
        self._store()
        # 원문에 없는 인용은 거부
        out, _ = self.box.execute("record_fact", {"claim": "c", "quote": "This sentence is not on the page at all.", "source_url": "https://notion.com/r"})
        self.assertFalse(out["ok"])
        # 정상 기록
        out, _ = self.box.execute("record_fact", {"claim": "출시", "quote": quote, "source_url": "https://notion.com/r"})
        self.assertTrue(out["ok"])
        self.assertEqual(self.state["facts"][0]["published"], "2026-11-20")
        # 중복 거부
        out, _ = self.box.execute("record_fact", {"claim": "출시2", "quote": quote, "source_url": "https://notion.com/r"})
        self.assertFalse(out["ok"])
        self.assertEqual(len(self.state["rejected_facts"]), 3)

    def test_budget(self):
        self.box.set_budget(0)
        out, _ = self.box.execute("web_search", {"query": "x"})
        self.assertIn("예산", out["error"])

    def test_unknown_tool_and_publish_gate(self):
        out, _ = self.box.execute("rm_rf", {})
        self.assertIn("error", out)
        self.assertIn("error", self.box.publish_briefing("<html>", "r1", approved=False))
        self.assertIn("error", self.box.publish_briefing("<html>", "../evil", approved=True))
        ok = self.box.publish_briefing("<html>", "r1", approved=True)
        self.assertTrue(ok["ok"])


NOTES_HTML = """<html><head><title>Release notes</title></head><body><main>
<h2>February 3, 2026</h2><p>Older entry: the export button moved to the share menu for every workspace owner today.</p>
<h2>January 20, 2026</h2><p>Voice mode now supports custom wake words for all paid subscribers on mobile devices.</p>
<p>Another sentence in the same entry that explains the rollout schedule in more detail for admins.</p>
</main></body></html>"""


class EntryDateTests(unittest.TestCase):
    def test_nearest_preceding_heading(self):
        from app.tools import entry_date_before
        text = extract_page(NOTES_HTML)["text"]
        found = entry_date_before(text, "Voice mode now supports custom wake words for all paid subscribers on mobile devices.")
        self.assertEqual(found[0], "2026-01-20")
        found2 = entry_date_before(text, "Older entry: the export button moved to the share menu for every workspace owner today.")
        self.assertEqual(found2[0], "2026-02-03")

    def test_formats_and_limits(self):
        from app.tools import entry_date_before
        self.assertEqual(entry_date_before("2026년 3월 5일 업데이트\n새 기능이 추가되었습니다 이것은 인용문입니다", "새 기능이 추가되었습니다 이것은 인용문입니다")[0], "2026-03-05")
        self.assertEqual(entry_date_before("20 Nov 2026 shipped. The quoted sentence lives here.", "The quoted sentence lives here.")[0], "2026-11-20")
        self.assertIsNone(entry_date_before("No dates here at all. The quoted sentence lives here.", "The quoted sentence lives here."))
        far = "Jan 2, 2026 " + "x " * 3000 + "The quoted sentence lives here."
        self.assertIsNone(entry_date_before(far, "The quoted sentence lives here."))  # 너무 멀면 다른 항목으로 본다
        self.assertIsNone(entry_date_before("Quote after date. Jan 2, 2026", "Quote after date."))  # 날짜가 인용문 뒤에 있으면 쓰지 않는다

    def test_quote_that_starts_with_its_own_date_heading(self):
        from app.tools import entry_date_before
        text = "December 10, 2026 Shop designs and merch for everyone. December 9, 2026 Connect your lab results and find care options today."
        found = entry_date_before(text, "December 9, 2026 Connect your lab results and find care options today.")
        self.assertEqual(found[0], "2026-12-09")  # 앞 항목(12월 10일)의 날짜로 잘못 붙지 않는다
        self.assertEqual(entry_date_before(text, "December 10, 2026 Shop designs and merch for everyone.")[0], "2026-12-10")

    def test_record_fact_uses_entry_date(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            state = new_state("t", None, "r")
            run_dir = tmp / "run"
            run_dir.mkdir()
            box = Toolbox(make_settings(tmp), run_dir, state)
            box._store_page("https://x.com/notes", extract_page(NOTES_HTML) | {"final_url": "https://x.com/notes"}, cached=False)
            out, _ = box.execute("record_fact", {"claim": "wake words", "source_url": "https://x.com/notes",
                                                 "quote": "Voice mode now supports custom wake words for all paid subscribers on mobile devices."})
            self.assertTrue(out["ok"])
            self.assertEqual((out["published"], out["date_kind"]), ("2026-01-20", "entry"))
            self.assertIn("항목 날짜 추정", state["facts"][0]["notes"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AdapterTests(unittest.TestCase):
    def test_schema_conversion(self):
        out = to_gemini_schema({"type": "object", "properties": {"a": {"type": "array", "items": {"type": "string"}}}})
        self.assertEqual(out["type"], "OBJECT")
        self.assertEqual(out["properties"]["a"]["items"]["type"], "STRING")

    def test_retry_then_success(self):
        sleeps = []
        llm = GeminiLLM("k", sleep=sleeps.append)
        calls = iter([(503, {"error": {"status": "UNAVAILABLE", "message": "busy"}}, 0.1),
                      (200, {"candidates": [{"content": {"role": "model", "parts": [{"text": "hi"}]}}],
                             "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1, "thoughtsTokenCount": 2}}, 0.2)])
        llm._post = lambda model, body: next(calls)
        r = llm.generate(model="m", system="", messages=[{"role": "user", "text": "x"}])
        self.assertEqual((r.text, r.retries, r.usage.total), ("hi", 1, 6))
        self.assertEqual(sleeps, [3])

    def test_quota_429_switches_to_second_key_without_waiting(self):
        sleeps = []
        llm = GeminiLLM("k1", sleep=sleeps.append, extra_keys=("k2",))
        used = []
        ok = (200, {"candidates": [{"content": {"role": "model", "parts": [{"text": "hi"}]}}], "usageMetadata": {}}, 0.1)

        def post(model, body):
            used.append(llm.api_key)
            return (429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "quota"}}, 0.1) if llm.api_key == "k1" else ok
        llm._post = post
        r = llm.generate(model="m", system="", messages=[{"role": "user", "text": "x"}])
        self.assertEqual((r.text, used, sleeps, llm.key_switches), ("hi", ["k1", "k2"], [], 1))
        llm.generate(model="m", system="", messages=[{"role": "user", "text": "x"}])
        self.assertEqual(used[-1], "k2")  # 한도가 찬 첫 키로 되돌아가지 않는다

    def test_all_keys_exhausted_falls_back_to_normal_backoff(self):
        sleeps = []
        llm = GeminiLLM("k1", sleep=sleeps.append, extra_keys=("k2",))
        llm._post = lambda model, body: (429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "quota"}}, 0.1)
        with self.assertRaises(LLMError) as caught:
            llm.generate(model="m", system="", messages=[{"role": "user", "text": "x"}])
        self.assertTrue(sleeps)
        self.assertNotIn("k1", str(caught.exception))

    def test_fatal_not_retried_and_fallback(self):
        llm = GeminiLLM("k", fallback_model="fb", sleep=lambda s: None)
        seen = []

        def post(model, body):
            seen.append(model)
            if model == "m":
                return 503, {}, 0.0
            return 200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}, 0.0
        llm._post = post
        r = llm.generate(model="m", system="", messages=[{"role": "user", "text": "x"}])
        self.assertTrue(r.fallback_used)
        self.assertEqual(seen.count("m"), 4)  # 첫 시도 + 재시도 3회
        llm2 = GeminiLLM("k", sleep=lambda s: None)
        llm2._post = lambda m, b: (400, {"error": {"message": "bad"}}, 0.0)
        from app.llm.base import LLMError
        with self.assertRaises(LLMError):
            llm2.generate(model="m", system="", messages=[{"role": "user", "text": "x"}])


GOOD_DRAFT = """# 각도 3가지
1. 새 기능 소개 [f1]
2. 요금제 영향 [f2]
3. 활용 팁 [f3]

# 선택한 각도와 이유
새 기능 소개 — 근거가 가장 많음 [f1]

# 카드뉴스 초안
""" + "\n".join(f"## 카드 {i}\n제목: 카드 제목 {i}\n강조: 제목\n본문: 내용 {i} [f{(i % 3) + 1}]" for i in range(1, 7)) + """

# 플랫폼 글
## Instagram
캡션: 새 기능이 나왔어요. [f1]
어떻게 쓰시겠어요?
해시태그: #AI #노션 #생산성 #업데이트
## Facebook
본문: 새 기능이 모든 유료 요금제에 열렸어요. [f1][f2] 여러분은 어떻게 쓰시겠어요?
## Threads
본문: 새 기능이 나왔어요. [f1] 어디에 써 보실래요?
## X
본문: 새 기능이 모든 유료 요금제에 열렸어요 [f1] #AI

# 쓰지 못한 내용
- 가격 비교: 근거 부족
"""


class FakeLLM(LLM):
    """역할별로 정해진 응답을 돌려주는 가짜 LLM."""

    def __init__(self, checker_verdicts):
        self.research_step = 0
        self.checker_verdicts = list(checker_verdicts)
        self.writer_calls = 0

    def generate(self, *, model, system, messages, tools=None, json_mode=False, temperature=None):
        usage = Usage(10, 5, 1)
        if tools:  # 리서처 루프
            self.research_step += 1
            quote = "The feature launched on 2026-11-20 for all paid plans."
            if self.research_step == 1:
                calls = [ToolCall("web_search", {"query": "notion ai", "include_domains": ["notion.com"]})]
            elif self.research_step == 2:
                calls = [ToolCall("fetch_page", {"url": "https://notion.com/r"})]
            elif self.research_step == 3:
                calls = [ToolCall("record_fact", {"claim": "c1", "quote": "invented quote that is not on the page", "source_url": "https://notion.com/r"}),
                         ToolCall("record_fact", {"claim": "c1", "quote": quote, "source_url": "https://notion.com/r"}),
                         ToolCall("record_fact", {"claim": "c2", "quote": "Notion AI now supports meeting notes that summarize calls automatically.", "source_url": "https://notion.com/r"}),
                         ToolCall("record_fact", {"claim": "c3", "quote": "The feature launched on 2026-11-20 for all paid plans. The feature launched on 2026-11-20", "source_url": "https://notion.com/r"}),
                         ToolCall("record_fact", {"claim": "dup", "quote": quote, "source_url": "https://notion.com/r"})]
            else:
                return LLMResponse("조사 끝", [], usage, None, model, 0.1)
            return LLMResponse("", calls, usage, {"role": "model", "parts": []}, model, 0.1)
        if json_mode:
            if "queries" in system:
                return LLMResponse(json.dumps({"queries": ["notion ai"], "preferred_domains": ["notion.com"]}), [], usage, None, model, 0.1)
            verdict = self.checker_verdicts.pop(0) if self.checker_verdicts else {"issues": []}
            return LLMResponse(json.dumps(verdict), [], usage, None, model, 0.1)
        self.writer_calls += 1
        return LLMResponse(GOOD_DRAFT, [], usage, None, model, 0.1)


class RenderAndPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.facts = [{"id": f"f{i}", "claim": f"claim {i}", "quote": f"quote {i} text", "source_url": "https://notion.com/r",
                       "source_title": "T", "source_author": None, "published": "2026-11-20", "date_kind": "published",
                       "retrieved": "2026-12-14", "page_file": "p1.txt", "official": True, "quote_verified": True, "notes": ""} for i in (1, 2, 3)]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_draft_and_issues(self):
        parsed = parse_draft(GOOD_DRAFT)
        self.assertEqual(len(parsed["card_list"]), 6)
        self.assertEqual(draft_issues(GOOD_DRAFT, self.facts), [])
        bad = GOOD_DRAFT.replace("[f2]", "[f9]")
        self.assertTrue(any(i["type"] == "no_basis" for i in draft_issues(bad, self.facts)))
        self.facts[0]["published"] = None
        self.assertTrue(any(i["type"] == "missing_date" for i in draft_issues(GOOD_DRAFT, self.facts)))

    def test_platform_posts_parse_and_final_text(self):
        parsed = parse_draft(GOOD_DRAFT)
        self.assertEqual(sorted(parsed["post_map"]), ["facebook", "instagram", "threads", "x"])
        self.assertEqual(parsed["post_map"]["instagram"]["hashtags"], ["#AI", "#노션", "#생산성", "#업데이트"])
        self.assertEqual(parsed["card_list"][0]["highlight"], "제목")
        finals = final_posts(parsed, self.facts)
        self.assertNotIn("[f1]", finals["instagram"]["text"])  # 근거 ID는 복사용 글에서 빠진다
        self.assertTrue(finals["instagram"]["text"].endswith("#AI #노션 #생산성 #업데이트"))
        for key in ("facebook", "threads", "x"):
            self.assertIn("https://notion.com/r", finals[key]["text"])  # 링크는 코드가 사실 목록에서 붙인다
        self.assertNotIn("https://", finals["instagram"]["text"])
        self.assertEqual(finals["x"]["size"], x_weight(finals["x"]["text"]))

    def test_x_weight_counts_hangul_double_and_links_as_23(self):
        self.assertEqual(x_weight("abc"), 3)
        self.assertEqual(x_weight("가나다"), 6)
        self.assertEqual(x_weight("가 https://example.com/a/very/long/path?x=1"), 2 + 1 + 23)

    def test_post_issues_catch_length_links_hashtags_and_missing_blocks(self):
        issues = lambda md: draft_issues(md, self.facts)
        long_x = GOOD_DRAFT.replace("본문: 새 기능이 모든 유료 요금제에 열렸어요 [f1] #AI", "본문: " + "가" * 130 + " [f1]")
        found = [i for i in issues(long_x) if i["where"] == "플랫폼 글 X"]
        self.assertEqual(len(found), 1)
        self.assertIn("한도를 넘었습니다", found[0]["detail"])  # 줄일 양을 숫자로 알려 준다
        self.assertEqual(found[0]["route_to"], "writer")
        fake_link = GOOD_DRAFT.replace("본문: 새 기능이 나왔어요. [f1] 어디에", "본문: 새 기능이 나왔어요. https://evil.example/x [f1] 어디에")
        self.assertTrue(any(i["type"] == "no_basis" and "링크" in i["detail"] for i in issues(fake_link)))
        few_tags = GOOD_DRAFT.replace("#AI #노션 #생산성 #업데이트", "#AI")
        self.assertTrue(any("해시태그" in i["detail"] for i in issues(few_tags)))
        no_x = GOOD_DRAFT.split("## X")[0] + "\n# 쓰지 못한 내용\n- 없음\n"
        self.assertTrue(any(i["where"] == "플랫폼 글 X" and i["type"] == "format" for i in issues(no_x)))
        no_ref = GOOD_DRAFT.replace("본문: 새 기능이 나왔어요. [f1] 어디에", "본문: 새 기능이 나왔어요. 어디에")
        self.assertTrue(any(i["where"] == "플랫폼 글 Threads" and i["type"] == "no_basis" for i in issues(no_ref)))
        self.assertEqual(draft_issues(no_x, self.facts, require_posts=False), [])  # 옛 실행의 초안은 글 없이도 구조 검사를 통과한다

    def test_cardnews_page_uses_facts_for_quote_source_and_date(self):
        state = new_state("Notion AI", None, "20261214-000000")
        state["draft"], state["facts"] = GOOD_DRAFT, self.facts
        specs = card_specs(state)
        self.assertEqual([s["kind"] for s in specs], ["cover", "fact", "fact", "fact", "fact", "closing"])
        self.assertEqual(specs[1]["quote"], "quote 3 text")  # 카드 2의 근거 [f3]에서 가져온 원문 인용 그대로
        self.assertEqual(specs[1]["host"], "notion.com")
        self.assertEqual(specs[1]["date"], "2026-11-20")
        page = render_cardnews(state)
        self.assertEqual(page.count('<article class="card a'), 6)
        self.assertIn("<em>제목</em>", page)  # 강조 단어는 제목 안에 있을 때만 칠한다
        self.assertNotIn("quote 3 text", page.split('aria-label="플랫폼별 글"')[0])  # 원문 인용은 카드 이미지에 넣지 않는다
        self.assertIn("notion.com · 발행일 2026-11-20", page)  # 출처·날짜 칩은 남긴다
        self.assertNotIn('class="win"', page)
        self.assertIn("script-src 'unsafe-inline'", page)
        self.assertNotIn("{{", page)
        self.assertNotIn("[f1]", page)  # 근거 ID는 화면과 이미지에 나오지 않는다
        for key in ("instagram", "facebook", "threads", "x"):
            self.assertIn(f'id="post-{key}"', page)

    def test_cover_without_own_fact_shows_primary_source(self):
        state = new_state("Notion AI", None, "20261214-000000")
        state["draft"], state["facts"] = GOOD_DRAFT.replace("본문: 내용 1 [f2]", "본문: 내용 1"), self.facts
        cover = card_specs(state)[0]
        self.assertEqual(cover["host"], "")  # 표지 자체에는 근거 ID가 없다
        page = render_cardnews(state)
        self.assertIn("<b>SOURCE</b>notion.com", page)  # 그래도 대표 출처를 보여 준다

    def test_cardnews_template_offers_every_theme_with_matching_css(self):
        from app.cardnews import CARDNEWS_TEMPLATE
        tpl = Path(CARDNEWS_TEMPLATE).read_text(encoding="utf-8")
        themes = ["dark", "paper", "blue", "butter", "white", "green", "navy"]
        for name in themes:
            self.assertIn(f'<option value="{name}"', tpl)
            if name != "dark":  # 기본(dark)은 속성 없이 기본 스타일을 쓴다
                self.assertIn(f'.card[data-theme="{name}"]', tpl)
        self.assertIn('THEMES = ["dark", "paper", "blue", "butter", "white", "green", "navy"]', tpl)

    def test_cardnews_background_images_alternate_and_degrade_without_files(self):
        from app.cardnews import background_uris, pic_html, render_cardnews
        uris = background_uris("Notion AI 최근 업데이트")
        self.assertEqual(sorted(uris), ["a", "b"])
        self.assertTrue(all(u.startswith("data:image/svg+xml;base64,") for u in uris.values()))
        self.assertEqual(background_uris("Notion AI 최근 업데이트"), uris)  # 같은 주제는 항상 같은 세트
        self.assertIn('class="pic pa"', pic_html(1, True))
        self.assertIn('class="pic pb"', pic_html(2, True))
        self.assertIn("pa flip", pic_html(3, True))  # 3·4번째 카드는 좌우를 뒤집는다
        self.assertNotIn("flip", pic_html(5, True))  # 5·6번째는 다시 원래 방향
        self.assertEqual(pic_html(1, False), "")
        self.assertEqual(background_uris("x", Path(tempfile.mkdtemp())), {})  # 파일이 없으면 옵션을 숨긴다
        state = new_state("테스트 주제", None, "20261214-000001")
        state["today"] = "2026-12-14"
        state["draft"] = "# 카드뉴스 초안\n\n### 카드 1\n제목: 표지\n본문: 내용\n"
        page = render_cardnews(state)
        self.assertNotIn("{{", page)  # 자리 표시자가 남지 않는다

    def test_cardnews_escapes_text_and_skips_unmatched_highlight(self):
        state = new_state("<img src=x onerror=alert(1)>", None, "20261214-000000")
        evil = GOOD_DRAFT.replace("제목: 카드 제목 2\n강조: 제목", "제목: <b>굵게</b> 제목\n강조: 없는말")
        state["draft"], state["facts"] = evil, self.facts
        page = render_cardnews(state)
        self.assertNotIn("<img src=x", page)
        self.assertNotIn("<b>굵게</b>", page)
        self.assertIn("&lt;b&gt;굵게&lt;/b&gt;", page)
        self.assertNotIn("<em>없는말</em>", page)

    def test_old_draft_without_posts_still_renders(self):
        state = new_state("t", None, "20261214-000000")
        state["draft"] = GOOD_DRAFT.split("# 플랫폼 글")[0] + "# 쓰지 못한 내용\n- 없음\n"
        state["facts"] = self.facts
        self.assertIn("플랫폼 글이 없습니다", render_cardnews(state))

    def test_selected_angle_section_is_not_swallowed_by_angles(self):
        # "선택한 각도와 이유" 제목이 "각도 3가지" 섹션으로 잘못 분류되어 요약이 '미정'이 되던 버그의 회귀 테스트
        parsed = parse_draft(GOOD_DRAFT)
        self.assertIn("근거가 가장 많음", parsed["selection"])
        self.assertNotIn("근거가 가장 많음", parsed["angles"])
        state = new_state("t", None, "20261214-000000")
        state["draft"] = GOOD_DRAFT
        state["facts"] = self.facts
        self.assertNotIn("미정", render_briefing(state))
        # 선택 줄이 "- 선택한 각도: ..." 라벨을 달고 와도 요약에 라벨이 두 번 나오지 않는다
        # 선택 이유 문장(작가의 설명)은 요약에 쓰지 않고, 고른 각도의 이름만 쓴다
        page = render_briefing(state)
        self.assertIn("선택한 각도: 새 기능 소개", page)
        self.assertNotIn("근거가 가장 많음", page.split("한 줄 요약")[1].split("핵심 사실")[0])
        # 어느 각도인지 모호하면 각도 문장을 쓰지 않는다
        state["draft"] = GOOD_DRAFT.replace("새 기능 소개 — 근거가 가장 많음 [f1]", "가장 풍부하고 명확한 각도를 골랐습니다.")
        self.assertNotIn("선택한 각도", render_briefing(state).split("핵심 사실")[0])

    def test_empty_skipped_section_is_hidden_and_sources_are_grouped(self):
        state = new_state("t", None, "20261214-000000")
        state["draft"] = GOOD_DRAFT.replace("# 쓰지 못한 내용", "# 쓰지 못한 내용\n- 없음 (모두 반영되었습니다.)") if "# 쓰지 못한 내용" in GOOD_DRAFT else GOOD_DRAFT + "\n# 쓰지 못한 내용\n- 없음 (모두 반영되었습니다.)\n"
        state["facts"] = self.facts  # 같은 URL·같은 날짜 3개
        page = render_briefing(state)
        self.assertIn("특별히 표시할 주의 사항이 없습니다", page)
        sources = page.split('id="src-f1"')[0].rsplit("<ol>", 1)[1] if False else page.split("출처 목록")[-1]
        self.assertEqual(sources.count("<li>"), 1)
        for fid in ("f1", "f2", "f3"):
            self.assertIn(f'id="src-{fid}"', page)

    def test_hype_words_are_flagged_in_cards_angles_and_posts(self):
        found = draft_issues(GOOD_DRAFT.replace("새 기능 소개 [f1]", "이미지 편집의 혁신 [f1]", 1), self.facts, require_posts=False)
        self.assertTrue(any(i["type"] == "overclaim" and i["where"].startswith("각도") for i in found))
        found = draft_issues(GOOD_DRAFT.replace("내용 1", "완벽한 내용 1", 1), self.facts, require_posts=False)
        self.assertTrue(any(i["type"] == "overclaim" and i["where"].startswith("카드") for i in found))

    def test_briefing_page_carries_its_own_csp(self):
        # 화면이 blob:로 페이지를 열면 서버의 CSP 응답 헤더가 사라지므로 페이지 자체에도 같은 정책이 있어야 한다
        state = new_state("t", None, "20261214-000000")
        state["draft"] = GOOD_DRAFT
        state["facts"] = self.facts
        page = render_briefing(state)
        self.assertIn('http-equiv="Content-Security-Policy"', page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("<script", page)

    def test_write_atomic_replaces_whole_file_without_leftovers(self):
        target = self.tmp / "state.json"
        write_atomic(target, '{"a": 1}')
        write_atomic(target, '{"a": 2}')
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"a": 2})
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["state.json"])  # .tmp가 남지 않는다

    def test_read_trace_skips_line_still_being_written(self):
        path = self.tmp / "trace.jsonl"
        self.assertEqual(read_trace(path), ([], 0))  # 파일이 아직 없어도 오류가 아니다
        path.write_text('{"n": 1}\n{"n": 2}\n{"n": 3', encoding="utf-8")  # 세 번째 줄은 쓰는 중
        events, nxt = read_trace(path)
        self.assertEqual([e["n"] for e in events], [1, 2])
        self.assertEqual(nxt, 2)  # 다음 호출은 쓰는 중이던 줄부터 다시 읽는다
        path.write_text('{"n": 1}\n{"n": 2}\n{"n": 3}\n', encoding="utf-8")
        events, nxt = read_trace(path, since=nxt)
        self.assertEqual([e["n"] for e in events], [3])
        self.assertEqual(nxt, 3)

    def test_missing_date_routing_follows_dated_fact_count(self):
        undated_two = [dict(f) for f in self.facts]
        undated_two[0]["published"] = None
        route = [i["route_to"] for i in draft_issues(GOOD_DRAFT, undated_two) if i["type"] == "missing_date"]
        self.assertTrue(route and set(route) == {"researcher"})  # 날짜 확인 2개 < 3 → 리서처가 날짜 있는 출처를 찾아야 함
        many = [dict(f, id=f"f{i}") for i, f in enumerate(self.facts * 2, 1)]
        many[0]["published"] = None
        route = [i["route_to"] for i in draft_issues(GOOD_DRAFT, many) if i["type"] == "missing_date"]
        self.assertTrue(route and set(route) == {"writer"})  # 날짜 확인 5개 ≥ 3 → 작가가 문장을 빼면 됨

    def test_undated_facts_trigger_supplement_then_abort(self):
        run, _ = self._run([{"issues": []}])
        run.state["facts"] = [dict(f, published=None if i else "2026-11-20") for i, f in enumerate(self.facts)]
        called = []
        run.research = lambda *a, **k: called.append(1) or ""
        with self.assertRaises(Abort) as ctx:
            run.ensure_usable_facts()
        self.assertEqual(len(called), 1)  # 보강 조사는 한 번만
        self.assertIn("날짜가 확인된 사실", str(ctx.exception))
        run.state["facts"] = [dict(f) for f in self.facts]
        run.ensure_usable_facts()  # 날짜 있는 사실 3개면 조사 없이 통과
        self.assertEqual(len(called), 1)

    def test_writer_sees_only_usable_facts(self):
        run, _ = self._run([{"issues": []}])
        run.state["facts"] = [dict(f, published=None if i == 0 else "2026-11-20") for i, f in enumerate(self.facts)]
        self.assertEqual([f["id"] for f in run.fact_view(usable_only=True)], ["f2", "f3"])
        self.assertEqual(len(run.fact_view()), 3)

    def test_draft_without_cards_is_not_sent_to_approval(self):
        run, _ = self._run([{"issues": []}])
        run.state["draft"] = "# 각도 3가지\n내용 없음\n# 카드뉴스 초안\n(비어 있음)"
        run.state["facts"] = self.facts
        run.check = lambda: {"verdict": "pass", "round": 1, "issues": [], "unchecked": [], "checked_sentences": 0}
        with self.assertRaises(Abort):
            run.stage_check_loop()
        self.assertNotEqual(run.state["stage"], "checked")

    def test_render_escapes_html(self):
        state = new_state("<script>alert(1)</script>", None, "r")
        state["facts"] = self.facts
        state["draft"] = GOOD_DRAFT
        out = render_briefing(state)
        self.assertNotIn("<script>alert(1)</script>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertNotIn("{{", out)

    def test_prompts_have_no_claude_code_tool_section(self):
        for role in ("researcher", "writer", "checker"):
            text = system_prompt(role, "2026-12-14", 8)
            self.assertNotIn("도구 사용 (환경별)", text)
            self.assertNotIn("__TODAY__", text)

    def _run(self, verdicts, **over):
        settings = make_settings(self.tmp, **over)
        llm = FakeLLM(verdicts)
        run = Run.create(settings, llm, "Notion AI", auto_approve=True, quiet=True)
        run.toolbox._web_search = lambda args: {"results": [{"title": "R", "url": "https://notion.com/r", "snippet": "s", "date": None}]}
        run.toolbox._fetch_page = lambda args: run.toolbox._store_page(
            args["url"], extract_page(HTML) | {"final_url": args["url"]}, cached=False)
        return run, llm

    def test_full_run_passes(self):
        run, llm = self._run([{"issues": []}])
        self.assertEqual(run.execute(), 0)
        s = run.state
        self.assertEqual(s["stage"], "published")
        self.assertEqual(len(s["facts"]), 3)  # 가짜 인용 1개와 중복 1개는 거부
        self.assertEqual(len(s["rejected_facts"]), 2)
        self.assertTrue(Path(s["output_path"]).is_file())
        self.assertGreater(s["metrics"]["tokens"]["input"], 0)

    def test_full_run_also_publishes_cardnews_and_survives_its_failure(self):
        run, _ = self._run([{"issues": []}])
        run.execute()
        self.assertTrue(Path(run.state["cardnews_path"]).is_file())
        self.assertIn("cardnews-", run.state["cardnews_path"])
        broken, _ = self._run([{"issues": []}])
        import app.pipeline as pipeline
        original = pipeline.render_cardnews
        pipeline.render_cardnews = lambda state: (_ for _ in ()).throw(ValueError("boom"))
        try:
            self.assertEqual(broken.execute(), 0)
        finally:
            pipeline.render_cardnews = original
        self.assertEqual(broken.state["stage"], "published")  # 카드 페이지가 실패해도 브리핑은 게시된다
        self.assertIsNone(broken.state["cardnews_path"])

    def test_writer_prompt_includes_platform_copy_skill(self):
        text = system_prompt("writer", "2026-12-14")
        self.assertIn("참고 스킬: platform-copy", text)
        self.assertIn("참고 스킬: card-news-writing", text)

    def test_rework_then_pass_and_limit(self):
        issue = {"where": "카드 2", "sentence": "x", "type": "overclaim", "detail": "과장", "route_to": "writer"}
        run, llm = self._run([{"issues": [issue]}, {"issues": []}])
        self.assertEqual(run.execute(), 0)
        self.assertEqual(run.state["rework_count"], 1)
        self.assertEqual(llm.writer_calls, 2)
        run2, _ = self._run([{"issues": [issue]}] * 5)
        run2.execute()
        self.assertEqual(run2.state["rework_count"], 2)  # 상한에서 멈추고 사람에게 넘긴다

    def test_resume_after_interrupt(self):
        run, llm = self._run([{"issues": []}])
        run.stage_plan()
        run.stage_approve_plan()
        run.save()
        again = Run.load(run.settings, FakeLLM([{"issues": []}]), run.state["run_id"], auto_approve=True, quiet=True)
        self.assertEqual(again.state["stage"], "plan_approved")
        again.toolbox._web_search = run.toolbox._web_search
        again.toolbox._fetch_page = lambda args: again.toolbox._store_page(args["url"], extract_page(HTML) | {"final_url": args["url"]}, cached=False)
        self.assertEqual(again.execute(), 0)
        self.assertEqual(again.state["stage"], "published")

    def test_token_limit_stops(self):
        run, _ = self._run([{"issues": []}], max_tokens=5)
        self.assertEqual(run.execute(), 1)
        self.assertIn("토큰 상한", run.state["aborted"])

    def test_verification_off_records_unmatched_and_eval_catches_it(self):
        from app.evaluate import failure_rows, measure, outcome_ok
        settings = make_settings(self.tmp, verify_quotes=False)

        class LyingLLM(FakeLLM):
            pass
        run = Run.create(settings, LyingLLM([{"issues": []}]), "Notion AI", auto_approve=True, quiet=True)
        run.toolbox._web_search = lambda args: {"results": []}
        run.toolbox._fetch_page = lambda args: run.toolbox._store_page(args["url"], extract_page(HTML) | {"final_url": args["url"]}, cached=False)
        run.execute()
        result = measure(run.state, run.run_dir)
        # 검증을 끄면 가짜 인용도 기록되지만, 평가기는 원문과 다시 대조해 불일치를 잡아낸다
        self.assertGreater(result["facts"], result["quote_match"])
        self.assertTrue(any("원문에 없는 인용" in row[3] for row in failure_rows([{**result, "scenario": "S", "setting": "B", "expect": "complete"}])))
        self.assertTrue(outcome_ok("complete", result) or not result["published"])
        self.assertTrue(outcome_ok("abort", {"published": False, "aborted": "근거 부족"}))
        self.assertFalse(outcome_ok("abort", {"published": True, "aborted": None}))

    def test_parse_json_fenced(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})


class LongFormatTests(unittest.TestCase):
    """숏폼 대본·블로그 초안: 파싱, 코드 검사, 최종 글, 페이지 조립."""

    FACTS = [
        {"id": "f1", "claim": "c1", "quote": "q1", "source_url": "https://a.example/1", "source_title": "문서 1", "published": "2026-12-01", "official": True},
        {"id": "f2", "claim": "c2", "quote": "q2", "source_url": "https://a.example/2", "source_title": "", "published": "2026-12-02", "official": True},
        {"id": "f3", "claim": "c3", "quote": "q3", "source_url": "https://a.example/3", "source_title": "문서 3", "published": None, "official": True},
    ]
    CARDS = "# 카드뉴스 초안\n" + "".join(f"## 카드 {n}\n제목: 제목{n}\n강조: 키\n본문: 본문 [f1]\n" for n in range(1, 6))

    def short(self, scenes=5, per=62, ref="[f1]"):
        body = "".join(f"## 장면 {n}\n대사: {'가' * per} {ref}\n화면: 자막\n" for n in range(1, scenes + 1))
        return "# 숏폼 대본\n제목: 영상 제목\n" + body

    def blog(self, sections=3, per=200, ref="[f1]", faq=2, tags=6, summary=3):
        body = "".join(f"## {n}. 소제목{n}\n{'나' * per} {ref}\n" for n in range(1, sections + 1))
        qa = "".join(f"Q{n}. 질문{n}입니까?\nA. **핵심 답{n}입니다.** {'보' * 120} [f1]\n" for n in range(1, faq + 1))
        return ("# 블로그 초안\n제목: 글 제목\n## 서두\n" + "서" * 120 + " **핵심 정답입니다.** [f1]\n" + body
                + "## 자주 묻는 질문\n" + qa + "## 3줄 요약\n" + "".join(f"{n}. 요약{n}\n" for n in range(1, summary + 1))
                + "## 태그\n" + " ".join(f"#태그{n}" for n in range(1, tags + 1)) + "\n")

    def issues(self, text, formats):
        return draft_issues(self.CARDS + text, self.FACTS, require_posts=False, formats=formats)

    def test_valid_short_and_blog_pass(self):
        found = self.issues(self.short() + self.blog(), ("short", "blog"))
        self.assertEqual([i["detail"] for i in found], [])

    def test_unrequested_format_is_ignored(self):
        self.assertEqual(self.issues("", ()), [])
        self.assertEqual(self.issues(self.short(scenes=1), ("blog",))[0]["where"], "블로그 초안")

    def test_short_limits_are_reported_with_numbers(self):
        details = " ".join(i["detail"] for i in self.issues(self.short(scenes=2, per=10), ("short",)))
        self.assertIn("장면은 4~6개", details)
        self.assertIn("20자", details)  # 대사 합계 20자 → 허용 180자까지 160자 이상 늘리라는 안내가 숫자와 함께 나온다
        too_long = " ".join(i["detail"] for i in self.issues(self.short(per=100), ("short",)))
        self.assertIn("줄이세요", too_long)

    def test_blog_requires_refs_known_ids_dates_and_no_links(self):
        no_ref = self.issues(self.blog(ref=""), ("blog",))
        self.assertTrue(any(i["type"] == "no_basis" and "소제목" in i["where"] for i in no_ref))
        unknown = self.issues(self.blog(ref="[f9]"), ("blog",))
        self.assertTrue(any("f9" in i["detail"] for i in unknown))
        undated = self.issues(self.blog(ref="[f3]"), ("blog",))
        self.assertTrue(any(i["type"] == "missing_date" for i in undated))
        link = self.issues(self.blog().replace("서서", "https://evil.example 서서", 1), ("blog",))
        self.assertTrue(any("링크" in i["detail"] for i in link))

    def test_blog_template_structure_is_checked(self):
        def details(text):
            return " ".join(i["detail"] for i in self.issues(text, ("blog",)))
        self.assertIn("3줄", details(self.blog(summary=2)))
        self.assertIn("태그", details(self.blog(tags=2)))
        self.assertIn("자주 묻는 질문", details(self.blog(faq=1)))
        self.assertIn("소제목", details(self.blog(sections=2)))
        self.assertIn("굵게", details(self.blog().replace("**핵심 정답입니다.** ", "")))
        self.assertIn("굵게", details(self.blog().replace("**핵심 답1입니다.**", "핵심 답1입니다.")))
        self.assertIn("경험", details(self.blog().replace("서서", "직접 써보니 서서", 1)))
        self.assertIn("인사·예고", details(self.blog().replace("서서", "자세히 알아보겠습니다 서서", 1)))

    def test_hype_words_are_flagged(self):
        found = self.issues(self.blog().replace("서서", "완벽하게 서서", 1), ("blog",))
        self.assertTrue(any(i["type"] == "overclaim" and "완벽" in i["detail"] for i in found))
        found = self.issues(self.short().replace("가가가", "혁신적 가가가", 1), ("short",))
        self.assertTrue(any(i["type"] == "overclaim" for i in found))

    def test_missing_sections_are_format_issues(self):
        found = self.issues("", ("short", "blog"))
        self.assertEqual(sorted(i["where"] for i in found), ["블로그 초안", "숏폼 대본"])

    def test_blog_final_follows_naver_template(self):
        from app.formats import blog_final
        parsed = parse_draft(self.CARDS + self.blog())["blog_draft"]
        final = blog_final(parsed, self.FACTS, "2026-12-14")["markdown"]
        self.assertTrue(final.startswith("[대표 썸네일"))
        self.assertIn("[글 제목]\n글 제목", final)
        self.assertIn("1. 소제목1\n(※ 스마트에디터", final)
        self.assertIn("📸 사진 3 첨부 위치", final)
        self.assertIn("자주 묻는 질문 (FAQ)", final)
        self.assertIn("Q2. 질문2입니까?\nA. **핵심 답2입니다.**", final)
        self.assertIn("💡 최종 3줄 요약\n1. 요약1", final)
        self.assertIn("정보 확인일: 2026년 12월 14일", final)
        self.assertIn("도움이 되셨다면", final)
        self.assertTrue(final.rstrip().endswith("#태그6"))
        self.assertNotIn("[f", final)

    def test_blog_sources_share_one_line_for_same_url(self):
        from app.formats import blog_final
        facts = [dict(self.FACTS[0]), dict(self.FACTS[1], source_url=self.FACTS[0]["source_url"])]
        draft = self.blog().replace("## 2. 소제목2\n" + "나" * 200 + " [f1]", "## 2. 소제목2\n" + "나" * 200 + " [f2]")
        final = blog_final(parse_draft(self.CARDS + draft)["blog_draft"], facts, "2026-12-14")
        self.assertEqual(final["sources"], 1)
        self.assertEqual(final["markdown"].count(self.FACTS[0]["source_url"]), 1)

    def test_cardnews_page_has_no_long_format_sections(self):
        state = new_state("토픽", None, "20261214-000000", ("short", "blog"))
        state.update(facts=self.FACTS, draft=self.CARDS + self.short() + self.blog())
        page = render_cardnews(state)
        self.assertNotIn('id="post-short"', page)
        self.assertNotIn('id="post-blog"', page)
        self.assertNotIn("{{", page)

    def test_korean_only_draft_check(self):
        found = draft_issues(self.CARDS + "\n家", self.FACTS, require_posts=False)
        self.assertTrue(any("한자" in i["detail"] for i in found))

    def test_format_status_for_screen(self):
        from app.formats import format_status
        state = new_state("토픽", None, "20261214-000000", ("short", "blog"))
        state["facts"] = self.FACTS
        self.assertEqual([i["state"] for i in format_status(state)], ["pending", "pending"])  # 초안 전
        state["draft"] = self.CARDS + self.short()
        got = {i["key"]: i for i in format_status(state)}
        self.assertEqual(got["short"]["state"], "ready")
        self.assertIn("대사:", got["short"]["text"])
        self.assertEqual(got["blog"]["state"], "missing")
        state["formats"] = []
        self.assertEqual(format_status(state), [])

    def test_format_page_renders_only_ready_requested_format(self):
        from app.formats import render_format_page
        state = new_state("토픽 <b>", None, "20261214-000000", ("short",))
        state.update(facts=self.FACTS, draft=self.CARDS + self.short() + self.blog())
        page = render_format_page("short", state)
        self.assertIn("숏폼 대본", page)
        self.assertNotIn("<b>", page)  # 주제 속 태그가 이스케이프된다
        self.assertNotIn("[f1]", page)
        self.assertIsNone(render_format_page("blog", state))  # 요청하지 않은 형식
        state["draft"] = ""
        self.assertIsNone(render_format_page("short", state))  # 아직 초안 전

    def test_writer_prompt_includes_only_requested_skills(self):
        base = system_prompt("writer", "2026-12-14")
        both = system_prompt("writer", "2026-12-14", formats=("short", "blog"))
        self.assertNotIn("# 참고 스킬: short-form-script", base)
        self.assertNotIn("# 참고 스킬: blog-writing", base)
        self.assertIn("# 참고 스킬: short-form-script", both)
        self.assertIn("# 참고 스킬: blog-writing", both)
        self.assertNotIn("__EXTRA_SECTIONS__", both)
        self.assertIn("# 숏폼 대본", both)


class FailureLimiterTests(unittest.TestCase):
    def test_blocks_after_per_key_limit_and_recovers_after_window(self):
        now = [0.0]
        lim = FailureLimiter(per_key=3, overall=100, window=600, clock=lambda: now[0])
        for _ in range(2):
            lim.fail("a")
        self.assertFalse(lim.blocked("a"))
        lim.fail("a")
        self.assertTrue(lim.blocked("a"))
        self.assertFalse(lim.blocked("b"))  # 다른 요청자는 영향 없음
        now[0] = 601
        self.assertFalse(lim.blocked("a"))  # 10분이 지나면 풀린다

    def test_overall_limit_blocks_everyone_even_with_changing_keys(self):
        lim = FailureLimiter(per_key=10, overall=5, window=600, clock=lambda: 0.0)
        for i in range(5):
            lim.fail(f"spoofed-{i}")  # 요청자 주소를 바꿔 가며 시도해도
        self.assertTrue(lim.blocked("new-key"))  # 전체 한도에서 막힌다


try:
    import app.web as web  # fastapi가 있는 환경(.venv)에서만 돈다
except ImportError:
    web = None


@unittest.skipIf(web is None, "fastapi가 없는 환경")
class WebGuardTests(unittest.TestCase):
    def setUp(self):
        import os
        from types import SimpleNamespace
        self.os, self.ns = os, SimpleNamespace
        self.tmp = Path(tempfile.mkdtemp())
        self.saved = (web.settings, dict(web._active), web._failures, os.environ.get("ACCESS_CODE"), os.environ.get("DAILY_RUN_LIMIT"))
        web.settings = make_settings(self.tmp)
        web._active.clear()
        web._failures = FailureLimiter(per_key=3, overall=100)
        os.environ["ACCESS_CODE"] = "right-code"
        web.get_llm_once = lambda: object()

    def tearDown(self):
        settings, active, failures, code, limit = self.saved
        web.settings, web._failures = settings, failures
        web._active.clear(); web._active.update(active)
        for key, value in (("ACCESS_CODE", code), ("DAILY_RUN_LIMIT", limit)):
            if value is None:
                self.os.environ.pop(key, None)
            else:
                self.os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    def request(self, ip="1.2.3.4"):
        return self.ns(headers={"x-forwarded-for": f"9.9.9.9, {ip}"}, client=self.ns(host="10.0.0.1"))

    def test_wrong_codes_lock_out_even_the_right_code(self):
        req = self.request()
        for _ in range(3):
            with self.assertRaises(web.HTTPException) as caught:
                web.check_access(req, "wrong")
            self.assertEqual(caught.exception.status_code, 401)
        with self.assertRaises(web.HTTPException) as caught:
            web.check_access(req, "right-code")
        self.assertEqual(caught.exception.status_code, 429)
        web.check_access(self.request("5.6.7.8"), "right-code")  # 다른 요청자는 들어간다

    def test_empty_code_is_not_counted_as_a_failure(self):
        req = self.request()
        for _ in range(10):
            with self.assertRaises(web.HTTPException):
                web.check_access(req, "")  # 화면을 여는 요청
        web.check_access(req, "right-code")

    def test_forged_first_forwarded_entry_does_not_change_the_key(self):
        a = self.ns(headers={"x-forwarded-for": "1.1.1.1, 7.7.7.7"}, client=self.ns(host="10.0.0.1"))
        b = self.ns(headers={"x-forwarded-for": "2.2.2.2, 7.7.7.7"}, client=self.ns(host="10.0.0.1"))
        self.assertEqual(web.client_key(a), web.client_key(b))

    def test_daily_limit_and_concurrency_hold_under_parallel_requests(self):
        import threading, time
        self.os.environ["DAILY_RUN_LIMIT"] = "2"
        web.MAX_CONCURRENT, saved_max = 10, web.MAX_CONCURRENT  # 이 시험은 일일 한도만 본다
        web.start = lambda run: None  # 스레드를 띄우지 않는다
        results = []

        def call():
            try:
                web.create_run(web.NewRun(topic="Notion AI", url=None))
                results.append("ok")
            except web.HTTPException as error:
                results.append(error.status_code)

        threads = [threading.Thread(target=call) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        web.MAX_CONCURRENT = saved_max
        self.assertEqual(results.count("ok"), 2, results)  # 한도 2를 넘겨 만들어지지 않는다
        self.assertEqual(results.count(429), 6)
        ids = [p.name for p in (self.tmp / "data" / "runs").iterdir()]
        self.assertEqual(len(ids), len(set(ids)))  # 같은 초에 만들어도 실행 폴더가 겹치지 않는다


if __name__ == "__main__":
    unittest.main()
