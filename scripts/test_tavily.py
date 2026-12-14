#!/usr/bin/env python3
"""Tavily 검색 API 시험 호출: 키 작동, 결과 형식, 날짜 필드, 크레딧 소모, 오류 형식을 확인한다.

사용법:
    python scripts/test_tavily.py ["검색어"]

- 추가 설치 없이 표준 라이브러리만 쓴다.
- 키는 요청 헤더로만 보내고 출력에 찍지 않는다.
- 실제 검색은 2번(일반, 뉴스) 호출해 크레딧을 2개 안팎 쓴다. 잘못된 키 시험은 크레딧을 쓰지 않는다.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = "https://api.tavily.com/search"


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def search(api_key: str, body: dict) -> tuple[int, dict, float]:
    request = urllib.request.Request(
        URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    start = time.time()
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read()), time.time() - start
    except urllib.error.HTTPError as error:
        try:
            payload = json.loads(error.read())
        except Exception:
            payload = {"detail": "응답 본문을 읽지 못함"}
        return error.code, payload, time.time() - start
    except Exception as error:
        return 0, {"detail": f"{type(error).__name__}: {error}"}, time.time() - start


def show(label: str, status: int, payload: dict, seconds: float) -> None:
    if status != 200:
        print(f"[{label}] 실패 HTTP {status} ({seconds:.1f}초): {json.dumps(payload, ensure_ascii=False)[:300]}")
        return
    results = payload.get("results", [])
    print(f"[{label}] 성공 ({seconds:.1f}초) 결과 {len(results)}건, 사용량 {payload.get('usage')}, 응답 필드 {sorted(payload.keys())}")
    for index, item in enumerate(results, 1):
        date = item.get("published_date") or "날짜 없음"
        print(f"  {index}. {item.get('title', '')[:60]}")
        print(f"     {item.get('url')}  | {date} | 점수 {item.get('score')}")
    if results:
        print(f"  결과 필드: {sorted(results[0].keys())}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    load_env(Path(__file__).resolve().parent.parent / ".env")
    api_key = os.environ.get("SEARCH_API_KEY", "")
    if not api_key:
        print("SEARCH_API_KEY가 비어 있습니다. .env를 확인하세요.")
        return 2
    query = sys.argv[1] if len(sys.argv) > 1 else "Notion AI release notes"

    base = {"query": query, "max_results": 5, "search_depth": "basic", "include_answer": False, "include_usage": True}

    status, payload, seconds = search(api_key, base)
    show("일반 검색", status, payload, seconds)
    if status != 200:
        return 1

    status2, payload2, seconds2 = search(api_key, {**base, "topic": "news", "days": 30})
    show("뉴스 검색(최근 30일)", status2, payload2, seconds2)

    # 오류 형식 확인: 가짜 키는 크레딧을 쓰지 않는다
    status3, payload3, seconds3 = search("tvly-invalid-test-key", base)
    show("잘못된 키(오류 형식 확인)", status3, payload3, seconds3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
