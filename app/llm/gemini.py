"""Gemini 어댑터 (REST, 표준 라이브러리만 사용). 503·429 등 일시 오류는 대기 후 재시도하고, 필요하면 대체 모델로 넘어간다."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .base import LLM, LLMError, LLMResponse, ToolCall, Usage

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
RETRY_STATUSES = {0, 429, 500, 502, 503, 504}
BACKOFF_SECONDS = (3, 8, 20)


def to_gemini_schema(schema):
    """JSON Schema의 type 값을 Gemini 형식(대문자)으로 바꾼다."""
    if isinstance(schema, dict):
        return {k: (v.upper() if k == "type" and isinstance(v, str) else to_gemini_schema(v)) for k, v in schema.items()}
    if isinstance(schema, list):
        return [to_gemini_schema(x) for x in schema]
    return schema


class GeminiLLM(LLM):
    def __init__(self, api_key: str, fallback_model: str = "", sleep=time.sleep, extra_keys=()):
        if not api_key:
            raise LLMError("GEMINI_API_KEY가 비어 있습니다. .env를 확인하세요.", fatal=True)
        # 첫 키의 한도(429)가 차면 다음 키로 넘어간다. 키를 로그나 오류 문장에 넣지 않는다.
        self.keys = [api_key] + [k for k in extra_keys if k and k != api_key]
        self.key_index = 0
        self.key_switches = 0
        self.api_key = self.keys[0]
        self.fallback_model = fallback_model
        self._sleep = sleep

    # ---- 형식 변환 -------------------------------------------------
    @staticmethod
    def _contents(messages: list[dict]) -> list[dict]:
        contents: list[dict] = []
        for message in messages:
            role = message["role"]
            if role == "user":
                contents.append({"role": "user", "parts": [{"text": message["text"]}]})
            elif role == "assistant":
                if message.get("raw"):
                    contents.append(message["raw"])  # 사고 서명 등 원본을 그대로 되돌린다
                else:
                    parts = []
                    if message.get("text"):
                        parts.append({"text": message["text"]})
                    for call in message.get("tool_calls", []):
                        parts.append({"functionCall": {"name": call["name"], "args": call["args"]}})
                    contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                parts = [{"functionResponse": {"name": r["name"], "response": r["response"]}} for r in message["results"]]
                contents.append({"role": "user", "parts": parts})
        return contents

    # ---- 호출 ------------------------------------------------------
    def _post(self, model: str, body: dict) -> tuple[int, dict, float]:
        request = urllib.request.Request(
            f"{BASE}/{model}:generateContent",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        start = time.time()
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.status, json.loads(response.read()), time.time() - start
        except urllib.error.HTTPError as error:
            try:
                payload = json.loads(error.read())
            except Exception:
                payload = {}
            return error.code, payload, time.time() - start
        except Exception as error:
            return 0, {"error": {"message": f"{type(error).__name__}: {error}"}}, time.time() - start

    def _call_with_retry(self, model: str, body: dict) -> LLMResponse:
        retries = 0
        total_seconds = 0.0
        last_message = ""
        switched = 0  # 이 호출에서 키를 바꾼 횟수. 모든 키를 한 번씩 써 봤으면 평소 대기·재시도로 돌아간다
        attempt = 0
        while attempt <= len(BACKOFF_SECONDS):
            status, payload, seconds = self._post(model, body)
            total_seconds += seconds
            if status == 200:
                return self._parse(model, payload, total_seconds, retries)
            error = payload.get("error", {}) if isinstance(payload, dict) else {}
            last_message = f"HTTP {status} {error.get('status', '')}: {str(error.get('message', ''))[:200]}"
            if status not in RETRY_STATUSES:
                raise LLMError(f"[{model}] {last_message}", fatal=True)
            if status == 429 and switched < len(self.keys) - 1:
                self.key_index = (self.key_index + 1) % len(self.keys)
                self.api_key = self.keys[self.key_index]
                self.key_switches += 1
                switched += 1
                retries += 1
                continue  # 다른 키는 한도가 따로이므로 기다리지 않고 바로 다시 보낸다
            if attempt < len(BACKOFF_SECONDS):
                retries += 1
                self._sleep(BACKOFF_SECONDS[attempt])
            attempt += 1
        raise LLMError(f"[{model}] 재시도 후에도 실패: {last_message}", fatal=False)

    @staticmethod
    def _parse(model: str, payload: dict, seconds: float, retries: int) -> LLMResponse:
        candidates = payload.get("candidates") or []
        if not candidates or "content" not in candidates[0]:
            reason = candidates[0].get("finishReason") if candidates else payload.get("promptFeedback")
            raise LLMError(f"[{model}] 빈 응답 ({reason})", fatal=False)
        content = candidates[0]["content"]
        parts = content.get("parts", [])
        text = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought")).strip()
        calls = [ToolCall(p["functionCall"]["name"], p["functionCall"].get("args", {}) or {}) for p in parts if "functionCall" in p]
        meta = payload.get("usageMetadata", {})
        usage = Usage(
            input=meta.get("promptTokenCount", 0),
            output=meta.get("candidatesTokenCount", 0),
            thinking=meta.get("thoughtsTokenCount", 0),
        )
        return LLMResponse(text=text, tool_calls=calls, usage=usage, raw=content, model=model, seconds=seconds, retries=retries)

    def generate(self, *, model, system, messages, tools=None, json_mode=False, temperature=None) -> LLMResponse:
        body: dict = {"contents": self._contents(messages)}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t["name"], "description": t["description"], "parameters": to_gemini_schema(t["parameters"])}
                for t in tools
            ]}]
            body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        generation: dict = {}
        if json_mode:
            generation["responseMimeType"] = "application/json"
        if temperature is not None:
            generation["temperature"] = temperature
        if generation:
            body["generationConfig"] = generation

        candidates = [model]
        if self.fallback_model and self.fallback_model != model:
            candidates.append(self.fallback_model)
        last_error: LLMError | None = None
        for index, name in enumerate(candidates):
            try:
                response = self._call_with_retry(name, body)
                response.fallback_used = index > 0
                return response
            except LLMError as error:
                last_error = error
                if error.fatal:
                    raise
        raise last_error  # type: ignore[misc]
