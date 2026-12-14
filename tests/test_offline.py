"""오프라인 시험: 네트워크·API 키 없이 도구, 렌더, 파이프라인(가짜 LLM)을 확인한다.

실행: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents import system_prompt
from app.config import Settings
from app.llm.base import LLM, LLMResponse, ToolCall, Usage
from app.llm.gemini import GeminiLLM, to_gemini_schema
from app.pipeline import Abort, Run, new_state, parse_json
from app.render import draft_issues, parse_draft, render_briefing
from app.tools import ToolError, Toolbox, check_public_url, extract_page, quote_in_text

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
""" + "\n".join(f"## 카드 {i}\n제목: 카드 제목 {i}\n본문: 내용 {i} [f{(i % 3) + 1}]" for i in range(1, 7)) + """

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


if __name__ == "__main__":
    unittest.main()
