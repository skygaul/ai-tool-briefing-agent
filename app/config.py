"""설정: .env와 환경변수에서 읽는다. 키와 모델 이름을 코드에 박지 않는다."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path | None = None) -> None:
    path = path or ROOT / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass
class Settings:
    provider: str
    gemini_api_key: str
    search_api_key: str
    model_researcher: str
    model_writer: str
    model_checker: str
    fallback_model: str
    data_dir: Path
    output_dir: Path
    max_tool_calls: int      # 조사 루프: 검색·열람 합계 상한
    max_rework: int          # 검수 반려 후 재작업 상한
    run_seconds: int         # 실행당 활성 시간 상한(사람 대기 시간 제외)
    max_tokens: int          # 실행당 토큰 상한
    price_in_per_m: float    # 100만 토큰당 입력 단가(USD). 무료 티어는 0
    price_out_per_m: float   # 100만 토큰당 출력(사고 포함) 단가(USD)
    tool_cache: bool         # 평가 재현성: 검색·페이지 결과 캐시 고정
    gemini_extra_keys: tuple = ()  # GEMINI_API_KEY_2, _3: 첫 키의 한도가 차면 쓴다
    verify_quotes: bool = True  # False면 record_fact가 원문 대조 없이 기록(평가용 비교 설정)

    def model_for(self, role: str) -> str:
        return {"researcher": self.model_researcher, "writer": self.model_writer, "checker": self.model_checker}[role]


def get_settings() -> Settings:
    load_env()
    default_model = "gemini-3.5-flash-lite"
    return Settings(
        provider=os.environ.get("LLM_PROVIDER", "gemini"),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        gemini_extra_keys=tuple(k for k in (os.environ.get("GEMINI_API_KEY_2", ""), os.environ.get("GEMINI_API_KEY_3", "")) if k),
        search_api_key=os.environ.get("SEARCH_API_KEY", ""),
        model_researcher=os.environ.get("LLM_MODEL_RESEARCHER", default_model),
        model_writer=os.environ.get("LLM_MODEL_WRITER", default_model),
        model_checker=os.environ.get("LLM_MODEL_FACT_CHECKER", default_model),
        fallback_model=os.environ.get("LLM_FALLBACK_MODEL", ""),
        data_dir=ROOT / os.environ.get("DATA_DIR", "data"),
        output_dir=ROOT / os.environ.get("OUTPUT_DIR", "output"),
        max_tool_calls=_int("MAX_TOOL_CALLS", 8),
        max_rework=_int("MAX_REWORK", 2),
        run_seconds=_int("RUN_SECONDS", 300),
        max_tokens=_int("MAX_TOKENS", 400_000),
        price_in_per_m=_float("PRICE_IN_PER_M", 0.0),
        price_out_per_m=_float("PRICE_OUT_PER_M", 0.0),
        tool_cache=os.environ.get("TOOL_CACHE", "0") == "1",
        verify_quotes=os.environ.get("VERIFY_QUOTES", "1") != "0",
    )
