#!/usr/bin/env python3
"""사실 목록의 quote가 저장된 페이지 본문에 실제로 있는지 확인한다.

사용법:
    python verify_quotes.py facts.json pages_dir out.json

- facts.json: 사실 레코드 배열 (id, quote, page_file 포함)
- pages_dir: 페이지 본문이 저장된 폴더 (page_file은 이 폴더 기준 파일 이름 또는 'pages/xx.txt')
- out.json: 각 레코드에 quote_verified(bool)와 verify_note를 붙인 결과
공백과 줄바꿈 차이는 무시하고 문자열 포함 여부만 본다.
"""
import json
import re
import sys
from pathlib import Path


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def verify(record: dict, pages_dir: Path) -> tuple[bool, str]:
    quote = normalize(record.get("quote") or "")
    if not quote:
        return False, "quote가 비어 있음"
    page_ref = record.get("page_file")
    if not page_ref:
        return False, "page_file이 없음"
    path = pages_dir / Path(page_ref).name
    if not path.is_file():
        return False, f"페이지 파일이 없음: {path.name}"
    body = normalize(path.read_text(encoding="utf-8", errors="replace"))
    if quote in body:
        return True, "원문에서 찾음"
    return False, "원문에서 찾지 못함"


def main() -> int:
    # Windows 콘솔 기본 인코딩(cp1252 등)에서도 한글 출력이 깨지거나 오류가 나지 않게 한다.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    facts_path, pages_dir, out_path = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    facts = json.loads(Path(facts_path).read_text(encoding="utf-8"))
    verified = 0
    for record in facts:
        ok, note = verify(record, pages_dir)
        record["quote_verified"] = ok
        record["verify_note"] = note
        verified += ok
    Path(out_path).write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"검증 통과 {verified}/{len(facts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
