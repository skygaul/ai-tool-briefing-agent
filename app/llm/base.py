"""LLM 공통 인터페이스. 에이전트 루프는 이 모듈의 형식만 다루고, 제공자(Gemini, Claude) 객체를 직접 쓰지 않는다.

메시지 형식(내부 공통):
  {"role": "user", "text": str}
  {"role": "assistant", "text": str, "tool_calls": [{"name": str, "args": dict}], "raw": Any}
  {"role": "tool", "results": [{"name": str, "response": dict}]}
`raw`는 어댑터가 되돌려 받은 원본 응답이다(예: Gemini 사고 서명 보존). 루프는 건드리지 않고 그대로 이어 붙인다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class LLMError(Exception):
    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal  # True면 재시도해도 소용없는 오류(키 오류, 잘못된 요청 등)


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    thinking: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output + self.thinking

    def add(self, other: "Usage") -> None:
        self.input += other.input
        self.output += other.output
        self.thinking += other.thinking

    def as_dict(self) -> dict:
        return {"input": self.input, "output": self.output, "thinking": self.thinking, "total": self.total}


@dataclass
class ToolCall:
    name: str
    args: dict


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCall]
    usage: Usage
    raw: Any
    model: str
    seconds: float
    retries: int = 0
    fallback_used: bool = False


class LLM:
    def generate(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict],
        tools: list[dict] | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> LLMResponse:
        raise NotImplementedError


def user_msg(text: str) -> dict:
    return {"role": "user", "text": text}


def assistant_msg(resp: LLMResponse) -> dict:
    return {
        "role": "assistant",
        "text": resp.text,
        "tool_calls": [{"name": c.name, "args": c.args} for c in resp.tool_calls],
        "raw": resp.raw,
    }


def tool_msg(results: list[dict]) -> dict:
    return {"role": "tool", "results": results}
