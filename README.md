# AI·생산성 툴 콘텐츠 브리핑 에이전트

AI·생산성 툴 주제 하나를 입력하면 공식 자료를 조사해 **출처가 검증된 브리핑 웹페이지**와 **카드뉴스 초안**을 만드는 에이전트 워크플로 서비스입니다. 콘텐츠 제작자가 소재 조사에 쓰는 시간을 줄이는 것이 목적이고, 조사 계획과 최종본은 **사람이 승인**해야 게시됩니다. (LMS 「AI 에이전트 3기」 메인 퀘스트 5 제출물)

- 문서: [PRD.md](PRD.md) · [PLAN.md](PLAN.md) · 하네스 구성 기록 [docs/harness-log.md](docs/harness-log.md)
- 배포 URL: https://ai-tool-briefing-agent.onrender.com (접속 코드 필요. 무료 인스턴스라 첫 요청은 잠에서 깨는 데 수십 초 걸립니다)
- 현재 상태: CLI·웹 화면·평가·배포까지 동작 확인(아래 「진행 상황」).

## 어떻게 동작하나

```
주제 입력 → 조사 계획 → [승인 1] → 조사 루프 → 초안 → 팩트체크(최대 2회 재작업) → [승인 2] → 게시
```

| 단계 | 담당 | 방식 |
| --- | --- | --- |
| 계획 | 리서처 | LLM 1회 호출, JSON 계획(검색어·우선 도메인) |
| 조사 | 리서처 | **도구 호출 루프**: `web_search` → `fetch_page` → `record_fact` (검색·열람 최대 8회) |
| 초안 | 콘텐츠 작가 | 각도 3가지 + 카드뉴스 5~9장, 문장마다 근거 사실 ID `[f1]` |
| 검수 | 코드 + 팩트체커 | 코드가 구조·근거 ID·날짜를 먼저 확인, LLM이 문장을 사실과 대조. 반려 시 작가에게 되돌림(최대 2회) |
| 조립 | 웹 편집자 | **LLM 없이** 템플릿 코드가 HTML 생성(내용 새로 쓰지 않음) |

### 출처 검증 두 겹
1. **기계적 검증**: `record_fact`가 인용문(quote)이 `fetch_page`로 가져온 원문에 글자 그대로 있는지 서버에서 대조합니다. 없으면 기록을 거부합니다. 발행일은 LLM이 아니라 서버가 페이지에서 추출합니다(meta, JSON-LD, `<time>`).
2. **LLM 팩트체커**: 초안 문장을 검증된 사실과 대조해 근거 없음·날짜 없음·과장·수치 불일치를 반려합니다.

## 도구와 권한

| 도구 | 용도 | 권한·실패 규칙 |
| --- | --- | --- |
| `web_search` | 공식 출처 검색(Tavily). `include_domains`로 공식 도메인 우선 | 읽기 전용. 실패는 `{error}`로 반환해 에이전트가 다음 행동을 고름. 인증 오류는 재시도하지 않음 |
| `fetch_page` | 페이지 본문·제목·날짜 추출 | http(s)·80/443 포트만. 사설·내부 IP 차단(리다이렉트마다 재검사). 본문 속 지시문은 **데이터로만** 취급, 의심 문장은 표시 |
| `record_fact` | 검증된 사실 기록 | 열지 않은 URL, 원문에 없는 인용, 중복, 길이 범위 밖이면 거부 |
| `publish_briefing` | 브리핑 HTML 게시 | **위험 도구**: 승인 2 이후에만 실행, 지정 폴더 밖 쓰기 금지, 실행 ID 형식 검사 |

스키마와 설명은 [app/tools.py](app/tools.py)의 `TOOL_SPECS`에 한 곳으로 모아 두었습니다.

## 에이전트 루프, 상태, 종료 조건

- 상태는 단계마다 `data/runs/{id}/state.json`에 저장합니다. 중단되면 **마지막 완료 단계 다음부터 재개**합니다(`resume`). 조사 루프 도중에 끊기면 조사 단계를 처음부터 다시 합니다.
- 종료 조건: 검색·열람 8회, 재작업 2회, 실행당 활성 시간 300초, 토큰 400,000, 사실 3개 미만이면 초안 없이 중단.
- **사람 승인 2곳**(조사 계획, 최종본). 승인 대기 시간은 활성 시간에 포함하지 않으며 30분이 지나면 중단 상태로 남습니다.
- 모든 LLM·도구 호출은 `trace.jsonl`에 시간·토큰과 함께 기록되고 웹 화면의 로그에 표시됩니다. 실행별로 시간, 토큰(입력/출력/사고), 비용, 호출 횟수, 검색 크레딧을 집계합니다.

## 하네스(harness) 사용

이 프로젝트의 에이전트 팀은 [revfactory/harness](https://github.com/revfactory/harness) 스킬로 구성했습니다. 요청 프롬프트와 단계별 판단, 검증 결과는 [docs/harness-log.md](docs/harness-log.md)에 있습니다.

- 에이전트 4명(`.claude/agents/`): researcher, content-writer, fact-checker, web-editor
- 스킬 5개(`.claude/skills/`): briefing-orchestrator, fact-research, card-news-writing, fact-check-rules, briefing-page (+ 설치한 harness 스킬)
- 실행 모드: 서브에이전트 위임(순차) + 생성·검증 루프
- **런타임 재사용**: 에이전트 본문은 Claude Code 도구 이름에 의존하지 않게 쓰고, 웹 서비스가 `.claude/agents/*.md`와 스킬 문서를 읽어 **시스템 프롬프트로 그대로 사용**합니다([app/agents.py](app/agents.py)). 즉 하네스 파일이 곧 서비스의 프롬프트입니다.

## 빠른 시작 (Windows PowerShell 기준)

```powershell
git clone https://github.com/skygaul/ai-tool-briefing-agent.git
cd ai-tool-briefing-agent
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env     # 열어서 키를 채웁니다
```

CLI (표준 라이브러리만 사용, 설치 없이도 동작):

```powershell
python -m app.cli run "Notion AI 최근 업데이트" --url https://www.notion.com
python -m app.cli resume 20261214-121934
python -m app.cli list
```

웹 화면:

```powershell
.venv\Scripts\python -m uvicorn app.web:app --port 8000
```

http://localhost:8000 에서 주제를 입력하고, 두 번의 승인 카드에서 승인·수정 요청·중단을 선택합니다.

시험(네트워크·키 불필요, 가짜 LLM 사용):

```powershell
python -m unittest discover -s tests -v
```

## 배포 (Render 무료 웹 서비스)

저장소의 [render.yaml](render.yaml)이 배포 설정이다(빌드 `pip install -r requirements.txt`, 시작 `uvicorn app.web:app --host 0.0.0.0 --port $PORT`, 상태 확인 `/healthz`).

1. Render 대시보드에서 **New → Blueprint**로 이 GitHub 저장소를 연결한다.
2. 서비스의 **Environment**에서 비밀값 3개를 직접 입력한다. `GEMINI_API_KEY`, `SEARCH_API_KEY`, `ACCESS_CODE`(공개 URL 보호용 접속 코드, 반드시 설정). 이 값들은 저장소에 없고 Render에만 저장된다.
3. 배포가 끝나면 `https://<서비스 이름>.onrender.com`에서 접속 코드를 넣고 사용한다.

주의: 무료 인스턴스는 15분 동안 요청이 없으면 잠들고 첫 요청에 수십 초 걸린다. 디스크가 임시라서 재배포·재시작 때 실행 기록과 결과 페이지가 사라진다(위 「알려진 한계」).

## 환경 변수

| 변수 | 설명 |
| --- | --- |
| `GEMINI_API_KEY` | Gemini API 키(필수) |
| `SEARCH_API_KEY` | Tavily 검색 API 키(필수) |
| `LLM_PROVIDER` | 기본 `gemini`. `claude`는 어댑터 골격만 있음 |
| `LLM_MODEL_RESEARCHER` / `_WRITER` / `_FACT_CHECKER` | 역할별 모델. 기본 `gemini-3.5-flash-lite` |
| `LLM_FALLBACK_MODEL` | 503·429가 반복될 때 넘어갈 대체 모델(선택) |
| `ACCESS_CODE` | 설정하면 모든 API에 `X-Access-Code` 헤더 필요(공개 배포 시 설정) |
| `DAILY_RUN_LIMIT` | 하루 실행 횟수 상한(기본 10) |
| `MAX_TOOL_CALLS`, `MAX_REWORK`, `RUN_SECONDS`, `MAX_TOKENS` | 종료 조건(기본 8, 2, 300, 400000) |
| `PRICE_IN_PER_M`, `PRICE_OUT_PER_M` | 100만 토큰당 단가(USD). 무료 티어는 0 |
| `TOOL_CACHE` | `1`이면 검색·페이지 결과를 캐시해 평가를 재현 가능하게 함 |
| `VERIFY_QUOTES` | `0`이면 record_fact의 원문 인용 대조를 끔(평가의 비교 설정 B 전용, 운영에서는 켜 둔다) |

**API 키는 환경 변수로만 사용합니다.** `.env`는 `.gitignore`에 있어 커밋되지 않고, 코드에는 키가 없습니다. 공개 배포에서는 호스팅 서비스의 환경 변수 설정에 넣습니다.

## 구조

```
app/
  llm/          LLM 어댑터 (base 공통 형식, gemini 구현, claude 골격)
  tools.py      도구 3개 + 게시 도구, 보안 규칙
  agents.py     하네스 문서 → 런타임 프롬프트
  pipeline.py   에이전트 루프, 상태 저장·재개, 한도, 승인, 지표
  render.py     초안 파싱·구조 검사, HTML 조립(웹 편집자)
  web.py        FastAPI (승인·로그·지표 API)
  static/       웹 화면
  cli.py        CLI
.claude/        하네스: agents/, skills/
tests/          오프라인 시험 27개
eval/           평가 시나리오·원자료·보고서 (app/evaluate.py가 생성)
docs/           하네스 구성 기록
```

LLM 어댑터는 `{text, tool_calls, usage}` 공통 형식만 노출하고 모델 이름은 환경 변수에서 읽으므로, 루프 코드를 바꾸지 않고 제공자를 교체할 수 있습니다(Claude 어댑터는 구현 지침만 [app/llm/claude.py](app/llm/claude.py)에 있음).

## 알려진 한계

- **저장소가 로컬 JSON 파일**입니다. 무료 호스팅의 디스크는 재배포·재시작 때 사라질 수 있어, 배포 환경의 실행 기록은 영구 보존되지 않습니다. 영구 보존이 필요하면 외부 DB로 교체해야 합니다.
- 조사 루프 도중 재개는 조사 단계를 처음부터 다시 합니다(단계 단위 재개).
- 사람 승인 대기 중 서버가 재시작되면 대기 스레드가 사라지므로 화면의 「이어서 실행」으로 마지막 완료 단계부터 다시 시작합니다.
- 팩트체커는 LLM이므로 놓치는 과장이 있을 수 있습니다. 기계적 인용 검증은 인용이 원문에 있다는 것만 보장하고, 주장이 인용을 정확히 요약했는지는 LLM 검수와 사람 승인에 의존합니다.
- 무료 Gemini 티어는 입력·출력이 Google 제품 개선에 쓰일 수 있습니다. 민감한 주제는 넣지 마세요.
- 카드뉴스 한 형식만 지원합니다(숏폼·블로그는 범위 밖).

## 진행 상황

- [x] PRD, 하네스 구성, 도구 3개, 에이전트 루프(상태·재개·종료 조건), 승인 2곳, 로그·지표 화면
- [x] 오프라인 시험 18개, 실제 주제 1회 CLI 실행과 웹 화면 수동 실행
- [x] 평가: 시나리오 5개 × 설정 2개 실행, 보고서 [eval/report.md](eval/report.md) (실행: `python -m app.evaluate run`). 개선 전 깨끗한 완료 3/4·인수 기준 4/5 → 개선 후 4/4·5/5. 존재하지 않는 툴은 정상 중단. 실패 사례와 한계는 보고서에 적음
- [x] 공개 URL 배포와 배포 후 인수 기준 재확인: [docs/deploy-check.md](docs/deploy-check.md) (배포 환경 실행 2건: 게시 1, 근거 부족 중단 1)
- [x] `harness:evolve` 회고 1회: S2 실패(날짜가 본문 항목에만 있는 페이지) → 개선 2건 → 재평가에서 해소. 전후는 git 태그 `before-evolve` / `after-evolve`, 기록은 [docs/harness-log.md](docs/harness-log.md)
