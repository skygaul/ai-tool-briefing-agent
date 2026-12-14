#!/usr/bin/env python3
"""Gemini API 시험 호출: 키 작동, 함수(도구) 호출 왕복, 사용량, 한도 오류를 확인한다.

사용법:
    python scripts/test_gemini.py [모델 이름 ...]
모델 이름을 생략하면 .env의 LLM_MODEL_* 값을 중복 없이 시험한다.

- 추가 설치 없이 표준 라이브러리만 쓴다.
- 키는 요청 헤더로만 보내고 출력에 찍지 않는다.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://generativelanguage.googleapis.com/v1beta/models"

SEARCH_TOOL = {
    "functionDeclarations": [
        {
            "name": "web_search",
            "description": "공식 문서·공지를 찾을 때 쓰는 웹 검색 도구. 사실을 확인하기 전에 먼저 호출한다.",
            "parameters": {
                "type": "OBJECT",
                "properties": {"query": {"type": "STRING", "description": "검색어"}},
                "required": ["query"],
            },
        }
    ]
}


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def call(model: str, api_key: str, body: dict) -> tuple[int, dict, float]:
    request = urllib.request.Request(
        f"{BASE}/{model}:generateContent",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    start = time.time()
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return response.status, json.loads(response.read()), time.time() - start
    except urllib.error.HTTPError as error:
        try:
            payload = json.loads(error.read())
        except Exception:
            payload = {"error": {"message": "응답 본문을 읽지 못함"}}
        return error.code, payload, time.time() - start
    except Exception as error:  # 네트워크 오류 등
        return 0, {"error": {"message": f"{type(error).__name__}: {error}"}}, time.time() - start


def describe_error(status: int, payload: dict) -> str:
    error = payload.get("error", {})
    message = str(error.get("message", ""))[:300]
    return f"HTTP {status} {error.get('status', '')}: {message}"


def usage_of(payload: dict) -> str:
    usage = payload.get("usageMetadata", {})
    return (
        f"입력 {usage.get('promptTokenCount', '?')} / 출력 {usage.get('candidatesTokenCount', '?')}"
        f" / 사고 {usage.get('thoughtsTokenCount', 0)} / 합계 {usage.get('totalTokenCount', '?')}"
    )


def text_of(payload: dict) -> str:
    parts = payload.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    return " ".join(p.get("text", "") for p in parts if "text" in p).strip()


def function_call_of(payload: dict):
    parts = payload.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    for part in parts:
        if "functionCall" in part:
            return part["functionCall"]
    return None


def test_model(model: str, api_key: str) -> dict:
    result = {"model": model, "plain": None, "function_call": None, "round_trip": None, "note": ""}
    print(f"\n=== {model}")

    # 1) 일반 호출
    status, payload, seconds = call(
        model, api_key,
        {"contents": [{"role": "user", "parts": [{"text": "한국어로 한 문장만: 팩트체크가 왜 중요한가?"}]}]},
    )
    if status != 200:
        result["plain"] = False
        result["note"] = describe_error(status, payload)
        print(f"  [일반 호출] 실패 ({seconds:.1f}초) {result['note']}")
        return result
    result["plain"] = True
    print(f"  [일반 호출] 성공 ({seconds:.1f}초) {usage_of(payload)}")
    print(f"    응답: {text_of(payload)[:120]}")

    # 2) 함수 호출: 모델이 도구를 부르는지
    contents = [{"role": "user", "parts": [{"text": "Notion AI의 최근 업데이트를 조사하려고 해. 먼저 검색 도구를 호출해서 공식 자료를 찾아줘."}]}]
    status, payload, seconds = call(
        model, api_key,
        {"contents": contents, "tools": [SEARCH_TOOL], "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}}},
    )
    if status != 200:
        result["function_call"] = False
        result["note"] = describe_error(status, payload)
        print(f"  [함수 호출] 실패 ({seconds:.1f}초) {result['note']}")
        return result
    call_part = function_call_of(payload)
    if not call_part:
        result["function_call"] = False
        result["note"] = "도구를 호출하지 않고 텍스트로 답함"
        print(f"  [함수 호출] 도구 호출 없음 ({seconds:.1f}초) 응답: {text_of(payload)[:100]}")
        return result
    result["function_call"] = True
    print(f"  [함수 호출] 성공 ({seconds:.1f}초) {call_part.get('name')}({json.dumps(call_part.get('args', {}), ensure_ascii=False)}) {usage_of(payload)}")

    # 3) 왕복: 도구 결과를 돌려주고 모델이 이어서 답하는지 (모델이 준 content를 그대로 되돌려 사고 서명도 보존)
    model_content = payload["candidates"][0]["content"]
    contents.append(model_content)
    contents.append({
        "role": "user",
        "parts": [{"functionResponse": {
            "name": call_part["name"],
            "response": {"results": [{"title": "(시험용 가짜 결과)", "url": "https://example.com/notion-ai", "snippet": "시험용 문장입니다.", "date": "2026-12-01"}]},
        }}],
    })
    status, payload, seconds = call(
        model, api_key,
        {"contents": contents, "tools": [SEARCH_TOOL], "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}}},
    )
    if status != 200:
        result["round_trip"] = False
        result["note"] = describe_error(status, payload)
        print(f"  [왕복] 실패 ({seconds:.1f}초) {result['note']}")
        return result
    result["round_trip"] = True
    print(f"  [왕복] 성공 ({seconds:.1f}초) {usage_of(payload)}")
    print(f"    응답: {(text_of(payload) or '(도구를 다시 호출함)')[:120]}")
    return result


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    load_env(Path(__file__).resolve().parent.parent / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        print("GEMINI_API_KEY가 비어 있습니다. .env를 확인하세요.")
        return 2

    models = sys.argv[1:]
    if not models:
        for name in ("LLM_MODEL_RESEARCHER", "LLM_MODEL_WRITER", "LLM_MODEL_FACT_CHECKER"):
            value = os.environ.get(name)
            if value and value not in models:
                models.append(value)
    print("시험할 모델:", ", ".join(models))

    results = [test_model(model, api_key) for model in models]

    print("\n=== 요약")
    print(f"{'모델':32} 일반  도구호출  왕복  비고")
    mark = {True: "O", False: "X", None: "-"}
    for r in results:
        print(f"{r['model']:32} {mark[r['plain']]:^4}  {mark[r['function_call']]:^6}  {mark[r['round_trip']]:^4}  {r['note']}")
    return 0 if all(r["round_trip"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
