"""Claude 어댑터 골격. 나중에 Claude API로 교체할 때 이 파일만 구현한다.

구현할 때 맞춰야 할 점 (내부 공통 형식 → Anthropic Messages API):
- system: 최상위 `system` 필드
- 메시지: user/assistant 교대. `tool` 역할은 user 메시지의 `tool_result` 블록으로 변환
- 도구: `tools=[{name, description, input_schema}]` (JSON Schema의 type은 소문자 그대로)
- 도구 호출: 응답 content의 `tool_use` 블록 → ToolCall, 사용량은 `usage.input_tokens/output_tokens`
- JSON 출력: 도구 사용(강제 tool_choice) 또는 프롬프트로 JSON을 요구하고 어댑터 바깥에서 검증
- OpenAI 호환 주소는 쓰지 않는다 (공식 문서가 테스트용으로 안내, strict·tool_choice·캐싱 제약)
"""
from __future__ import annotations

from .base import LLM, LLMError


class ClaudeLLM(LLM):
    def __init__(self, *args, **kwargs):
        raise LLMError("Claude 어댑터는 아직 구현되지 않았습니다. app/llm/claude.py를 구현한 뒤 LLM_PROVIDER=claude로 바꾸세요.", fatal=True)
