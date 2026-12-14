"""CLI 진입점.

    python -m app.cli run "Notion AI 최근 업데이트" [--url https://...] [--auto-approve] [--cache]
    python -m app.cli resume 20261214-231500
    python -m app.cli list
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .config import get_settings
from .llm import LLMError, get_llm
from .pipeline import Abort, Run


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="briefing-agent", description="FactBrew: AI·생산성 툴 콘텐츠 브리핑 에이전트")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="새 주제로 실행")
    run_p.add_argument("topic")
    run_p.add_argument("--url", help="공식 URL(선택)")
    run_p.add_argument("--auto-approve", action="store_true", help="승인 단계를 자동 통과(평가·시험용, 기록에 auto로 남음)")
    run_p.add_argument("--formats", default="", help="추가 형식(쉼표로 구분): short(숏폼 대본), blog(블로그 초안)")
    run_p.add_argument("--cache", action="store_true", help="검색·페이지 결과를 캐시에 고정(평가 재현성)")

    resume_p = sub.add_parser("resume", help="중단된 실행을 마지막 완료 단계 다음부터 이어 가기")
    resume_p.add_argument("run_id")
    resume_p.add_argument("--auto-approve", action="store_true")

    sub.add_parser("list", help="지난 실행 목록")

    args = parser.parse_args(argv)
    if getattr(args, "cache", False):
        os.environ["TOOL_CACHE"] = "1"
    settings = get_settings()

    if args.command == "list":
        runs_dir = settings.data_dir / "runs"
        if not runs_dir.is_dir():
            print("실행 기록이 없습니다.")
            return 0
        for path in sorted(runs_dir.iterdir()):
            state_file = path / "state.json"
            if state_file.is_file():
                s = json.loads(state_file.read_text(encoding="utf-8"))
                print(f"{s['run_id']}  {s['stage']:<15} 사실 {len(s['facts'])}개  {s['topic']}" + (f"  [{s['aborted']}]" if s.get("aborted") else ""))
        return 0

    try:
        llm = get_llm(settings)
        if args.command == "run":
            run = Run.create(settings, llm, args.topic, args.url, formats=[f for f in ("short", "blog") if f in args.formats.split(",")], auto_approve=args.auto_approve)
            run.say(f"실행 ID {run.state['run_id']} · 모델 {settings.model_researcher} · 오늘 {run.state['today']}")
        else:
            run = Run.load(settings, llm, args.run_id, auto_approve=args.auto_approve)
            run.say(f"실행 {args.run_id}를 '{run.state['stage']}' 단계 다음부터 이어 갑니다.")
        return run.execute()
    except (Abort, LLMError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
