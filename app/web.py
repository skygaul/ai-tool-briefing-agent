"""웹 서비스: FastAPI. 실행은 백그라운드 스레드에서 돌고, 화면은 폴링으로 상태·로그를 읽는다.

- 승인 1·2는 WebRun.ask()가 브라우저의 응답이 올 때까지 기다리는 방식이다(대기 시간은 활성 시간에 넣지 않는다).
- 접속 코드(ACCESS_CODE)가 설정돼 있으면 모든 API에 X-Access-Code 헤더가 필요하다. 하루 실행 횟수는 DAILY_RUN_LIMIT로 제한한다.
- 서버를 재시작하면 대기 중이던 실행의 스레드는 사라지지만 state.json이 남아 있어 /resume으로 이어 갈 수 있다.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import threading
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .config import ROOT, Settings, get_settings
from .formats import format_status, render_format_page
from .llm import LLMError, get_llm
from .pipeline import STAGES, Abort, Run
from .throttle import FailureLimiter
from .tools import read_trace, write_atomic

RUN_ID = re.compile(r"^\d{8}-\d{6}$")
APPROVAL_TIMEOUT = 30 * 60  # 사람이 이 시간 안에 응답하지 않으면 실행을 중단 상태로 남긴다
MAX_CONCURRENT = 2

settings: Settings = get_settings()
app = FastAPI(title="FactBrew · AI·생산성 툴 브리핑 에이전트")
_llm = None
_active: dict[str, "WebRun"] = {}
_lock = threading.Lock()
_failures = FailureLimiter()  # 접속 코드 시도 제한(요청자별 10회, 전체 100회 / 10분)


class WebRun(Run):
    """승인 단계에서 CLI 입력 대신 웹 응답을 기다리는 실행."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, quiet=True, **kwargs)
        self.waiting: dict | None = None
        self._event = threading.Event()
        self._reply = ""

    def ask(self, prompt: str) -> str:
        kind = "plan" if self.phase == "approve_plan" else "final"
        self.waiting = {"kind": kind, "since": date.today().isoformat()}
        self.log("waiting_approval", which=kind)
        self._event.clear()
        got = self._event.wait(APPROVAL_TIMEOUT)
        self.waiting = None
        if not got:
            raise Abort("승인 대기 시간(30분)이 지나 중단했습니다. 이어서 하려면 다시 시작하세요.")
        return self._reply

    def answer(self, reply: str) -> bool:
        if self.waiting is None:
            return False
        self._reply = reply
        self._event.set()
        return True


def get_llm_once():
    global _llm
    if _llm is None:
        _llm = get_llm(settings)
    return _llm


def client_key(request: Request) -> str:
    """요청자 구분 키. 프록시 뒤에서는 마지막 X-Forwarded-For 항목(프록시가 덧붙인 값)을 쓰고, 없으면 연결 주소를 쓴다."""
    forwarded = request.headers.get("x-forwarded-for", "")
    last = forwarded.split(",")[-1].strip()
    return last or (request.client.host if request.client else "unknown")


def check_access(request: Request, x_access_code: str = Header(default="")) -> None:
    code = os.environ.get("ACCESS_CODE", "")
    if not code:
        return
    key = client_key(request)
    if _failures.blocked(key):
        raise HTTPException(429, "접속 코드를 너무 많이 틀렸습니다. 10분 뒤에 다시 시도하세요.")
    if not hmac.compare_digest(x_access_code.encode(), code.encode()):
        if x_access_code:  # 코드를 아직 넣지 않은 요청(화면이 열릴 때)은 실패로 세지 않는다
            _failures.fail(key)
        raise HTTPException(401, "접속 코드가 필요합니다.")


def run_dir(run_id: str) -> Path:
    if not RUN_ID.match(run_id):
        raise HTTPException(400, "잘못된 실행 ID입니다.")
    return settings.data_dir / "runs" / run_id


def read_state(run_id: str) -> dict:
    path = run_dir(run_id) / "state.json"
    if not path.is_file():
        raise HTTPException(404, "실행 기록이 없습니다.")
    return json.loads(path.read_text(encoding="utf-8"))


def runs_today() -> int:
    runs = settings.data_dir / "runs"
    if not runs.is_dir():
        return 0
    prefix = date.today().strftime("%Y%m%d")
    return sum(1 for p in runs.iterdir() if p.name.startswith(prefix))


def start(run: WebRun) -> None:
    """이미 _active에 등록된 실행을 백그라운드 스레드로 시작한다."""
    def target():
        try:
            run.execute()
        except Exception as error:  # 예기치 못한 오류도 화면에 남긴다
            run.state["aborted"] = f"내부 오류: {type(error).__name__}: {error}"
            run.save()
        finally:
            with _lock:
                _active.pop(run.state["run_id"], None)

    threading.Thread(target=target, daemon=True).start()


def status_of(state: dict, run_id: str) -> str:
    active = _active.get(run_id)
    if active:
        return "waiting" if active.waiting else "running"
    if state["stage"] == "published":
        return "done"
    return "stopped"


class NewRun(BaseModel):
    topic: str = Field(min_length=2, max_length=120)
    url: str | None = Field(default=None, max_length=300)
    formats: list[str] = Field(default_factory=list, max_length=2)


class Approval(BaseModel):
    action: str = Field(pattern="^(approve|edit|quit)$")
    text: str = Field(default="", max_length=500)


@app.get("/healthz")
def healthz():
    """호스팅 서비스의 상태 확인용(인증·외부 호출 없음)."""
    return {"ok": True}


@app.get("/api/config")
def config():
    """접속 코드 필요 여부만 알려 준다(인증 불필요)."""
    return {"needs_code": bool(os.environ.get("ACCESS_CODE")), "model": settings.model_researcher,
            "limits": {"tool_calls": settings.max_tool_calls, "rework": settings.max_rework,
                       "seconds": settings.run_seconds, "tokens": settings.max_tokens}}


@app.post("/api/runs", dependencies=[Depends(check_access)])
def create_run(body: NewRun):
    topic = " ".join(body.topic.split())
    url = (body.url or "").strip() or None
    if url and not re.match(r"^https?://", url):
        raise HTTPException(400, "URL은 http:// 또는 https://로 시작해야 합니다.")
    formats = [f for f in ("short", "blog") if f in body.formats]
    if any(f not in ("short", "blog") for f in body.formats):
        raise HTTPException(400, "형식은 short 또는 blog만 고를 수 있습니다.")
    limit = int(os.environ.get("DAILY_RUN_LIMIT", "10") or 10)
    # 한도·동시 실행 검사와 실행 생성·등록을 한 번에 한다. 나눠서 하면 동시에 온 요청이 둘 다 검사를 통과한다.
    with _lock:
        if runs_today() >= limit:
            raise HTTPException(429, f"오늘 실행 한도({limit}회)에 도달했습니다.")
        if len(_active) >= MAX_CONCURRENT:
            raise HTTPException(429, "동시에 실행할 수 있는 수를 넘었습니다. 잠시 후 다시 시도하세요.")
        try:
            run = WebRun.create(settings, get_llm_once(), topic, url, formats)
        except LLMError as error:
            raise HTTPException(500, f"LLM 설정 오류: {error}")
        _active[run.state["run_id"]] = run
    start(run)
    return {"run_id": run.state["run_id"]}


@app.get("/api/runs", dependencies=[Depends(check_access)])
def list_runs():
    runs = settings.data_dir / "runs"
    out = []
    if runs.is_dir():
        for path in sorted(runs.iterdir(), reverse=True)[:30]:
            sf = path / "state.json"
            if sf.is_file() and RUN_ID.match(path.name):
                s = json.loads(sf.read_text(encoding="utf-8"))
                out.append({"run_id": s["run_id"], "topic": s["topic"], "stage": s["stage"], "status": status_of(s, s["run_id"]),
                            "facts": len(s["facts"]), "aborted": s.get("aborted"), "formats": s.get("formats") or []})
    return out


@app.get("/api/runs/{run_id}", dependencies=[Depends(check_access)])
def get_run(run_id: str):
    state = read_state(run_id)
    active = _active.get(run_id)
    return {
        "run_id": run_id, "topic": state["topic"], "url": state["url"], "stage": state["stage"],
        "stages": STAGES, "status": status_of(state, run_id), "waiting": active.waiting["kind"] if active and active.waiting else None,
        "aborted": state["aborted"], "plan": state["plan"], "facts": state["facts"], "rejected_facts": state["rejected_facts"],
        "draft": state["draft"], "verdicts": state["verdicts"], "rework_count": state["rework_count"],
        "approvals": state["approvals"], "metrics": state["metrics"], "has_output": bool(state["output_path"]),
        "has_cardnews": bool(state.get("cardnews_path")),
        "formats": format_status(state),
    }


@app.get("/api/runs/{run_id}/trace", dependencies=[Depends(check_access)])
def get_trace(run_id: str, since: int = 0):
    events, next_index = read_trace(run_dir(run_id) / "trace.jsonl", max(since, 0))
    return {"events": events, "next": next_index}


@app.post("/api/runs/{run_id}/approve", dependencies=[Depends(check_access)])
def approve(run_id: str, body: Approval):
    run = _active.get(run_id)
    if not run or not run.waiting:
        raise HTTPException(409, "지금은 승인을 기다리는 상태가 아닙니다.")
    if body.action == "edit" and not body.text.strip():
        raise HTTPException(400, "수정 내용을 입력하세요.")
    reply = {"approve": "", "quit": "q", "edit": body.text.strip()}[body.action]
    if reply.lower() == "q" and body.action == "edit":
        reply = "q "  # 수정 지시 'q'가 중단으로 오해되지 않게 한다
    run.answer(reply)
    return {"ok": True}


@app.post("/api/runs/{run_id}/resume", dependencies=[Depends(check_access)])
def resume(run_id: str):
    state = read_state(run_id)
    if state["stage"] == "published":
        raise HTTPException(409, "이미 완료된 실행입니다.")
    with _lock:  # 이미 실행 중인지, 동시 실행 수를 넘는지 확인하고 등록까지 한 번에 한다
        if run_id in _active:
            raise HTTPException(409, "이미 실행 중입니다.")
        if len(_active) >= MAX_CONCURRENT:
            raise HTTPException(429, "동시에 실행할 수 있는 수를 넘었습니다.")
        state["aborted"] = None
        write_atomic(run_dir(run_id) / "state.json", json.dumps(state, ensure_ascii=False, indent=2))
        run = WebRun.load(settings, get_llm_once(), run_id)
        _active[run_id] = run
    start(run)
    return {"ok": True}


@app.get("/briefing/{run_id}", dependencies=[Depends(check_access)])
def briefing(run_id: str):
    path = (settings.output_dir / f"briefing-{run_id}.html")
    if not RUN_ID.match(run_id) or not path.is_file():
        raise HTTPException(404, "결과 파일이 없습니다.")
    return HTMLResponse(path.read_text(encoding="utf-8"),
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:"})


@app.get("/cardnews/{run_id}", dependencies=[Depends(check_access)])
def cardnews(run_id: str):
    path = (settings.output_dir / f"cardnews-{run_id}.html")
    if not RUN_ID.match(run_id) or not path.is_file():
        raise HTTPException(404, "카드뉴스 페이지가 없습니다.")
    # 이미지 저장·복사에 인라인 스크립트가 필요하다. 외부 연결은 모두 막는다.
    return HTMLResponse(path.read_text(encoding="utf-8"),
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:"})


@app.get("/format/{kind}/{run_id}", dependencies=[Depends(check_access)])
def format_page(kind: str, run_id: str):
    if kind not in ("short", "blog") or not RUN_ID.match(run_id):
        raise HTTPException(404, "페이지가 없습니다.")
    page = render_format_page(kind, read_state(run_id))
    if page is None:
        raise HTTPException(404, "아직 만들어지지 않았거나 요청하지 않은 형식입니다.")
    return HTMLResponse(page, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"})


@app.get("/")
def index():
    return FileResponse(ROOT / "app" / "static" / "index.html", headers={"Cache-Control": "no-store"})


@app.exception_handler(Abort)
def abort_handler(_, error):
    return JSONResponse({"detail": str(error)}, status_code=400)
