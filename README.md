# FactBrew — AI·생산성 툴 콘텐츠 브리핑 에이전트

FactBrew는 AI·생산성 툴 주제 하나를 입력하면 공식 자료를 조사해 **출처가 검증된 브리핑 웹페이지**와 **카드뉴스 초안**을 만들어 주는 에이전트 워크플로 서비스입니다. 같은 초안으로 **카드 이미지(PNG)와 Instagram·Facebook·Threads·X 게시글**도 한 페이지에 만들어, 이미지 저장과 글 복사까지 한 번에 할 수 있습니다. 콘텐츠 제작자가 소재 조사와 출처 대조에 쓰는 시간을 줄이는 것이 목적이고, 조사 계획과 최종본은 **사람이 두 번 승인해야** 게시됩니다.

LMS 「AI 에이전트 3기」 메인 퀘스트 5 제출물입니다.

| | |
| --- | --- |
| 배포 서비스 | https://ai-tool-briefing-agent.onrender.com |
| 접속 코드 | 제출 폼에 적어 두었습니다. (저장소가 공개라 여기에는 적지 않습니다) |
| 저장소 | https://github.com/skygaul/ai-tool-briefing-agent |
| 기획 문서 | [PRD.md](PRD.md) · [PLAN.md](PLAN.md) |
| 평가 보고서 | [eval/report.md](eval/report.md) |
| 배포 후 확인 | [docs/deploy-check.md](docs/deploy-check.md) |
| 하네스 사용 기록 | [docs/harness-log.md](docs/harness-log.md) |

## 3분 체험 안내

배포 서비스를 직접 실행해 보시는 순서입니다. 한 번 실행하는 데 15~30초 걸리고, 중간에 승인 화면이 두 번 나옵니다.

1. https://ai-tool-briefing-agent.onrender.com 을 엽니다.
   - 무료 호스팅이라 한동안 아무도 쓰지 않았다면 첫 화면이 뜨기까지 **50초 안팎** 걸릴 수 있습니다. 기다리면 열립니다.
2. 오른쪽 위 **접속 코드** 칸에 제출 폼에 적힌 코드를 입력합니다.
3. 왼쪽 **새 브리핑**에 주제를 넣고 **시작**을 누릅니다. 예: `Notion AI 최근 업데이트` (공식 URL 칸에는 `https://www.notion.com`).
4. **승인 1 · 조사 계획 확인** 카드가 뜨면 검색어와 우선 도메인을 보고 **승인**을 누릅니다. 수정 지시를 적거나 중단할 수도 있습니다.
5. 아래의 **실행 지표**와 **실행 로그(trace)**가 갱신되는 것을 볼 수 있습니다. 어떤 도구를 어떤 입력으로 불렀고 무엇을 받았는지, 시간·토큰·비용이 단계마다 나옵니다.
6. **승인 2 · 최종본 확인** 카드가 뜨면 사실 개수, 제외된 시도, 재작업 횟수, 검수 결과와 초안 전문을 읽고 **승인**을 누릅니다. 승인해야만 페이지가 게시됩니다.
7. **브리핑 페이지 열기**로 결과를 확인합니다. 사실마다 원문 인용과 출처 링크, 발행일이 붙어 있습니다.
8. **카드뉴스 이미지·글 열기**로 카드 이미지와 플랫폼별 글을 확인합니다. 카드별 **PNG 저장**, **모든 이미지 저장(zip)**, 글마다 **복사** 버튼이 있고, 계정 이름 칸에 입력하면 모든 카드에 바로 반영됩니다. 글자 수는 플랫폼 규칙(X는 한글 2자, 링크 23자)으로 세어 보여 줍니다.

근거가 없을 때의 동작도 보고 싶다면 존재하지 않는 툴 이름(예: `Zorbflux Notes 앱의 AI 요약 기능`)을 넣어 보세요. 지어내지 않고 "근거 부족"으로 중단합니다.

알아 두실 점
- 하루 실행 횟수 제한(배포 환경은 30회)이 심사자 모두에게 함께 적용됩니다. 동시 실행은 2개까지입니다.
- 접속 코드를 10분 안에 10번(서비스 전체로는 100번) 틀리면 10분간 그 요청자(전체)의 시도를 막습니다. 코드를 입력하지 않은 요청은 세지 않습니다.
- 무료 호스팅의 디스크는 재배포 때 초기화되어 지난 실행 목록이 비어 있을 수 있습니다.
- 서비스는 Gemini 무료 티어를 씁니다. 입력한 주제와 공개 웹 자료가 Google 제품 개선에 쓰일 수 있으니 민감한 내용은 넣지 마세요.

## 화면 캡처

실제 배포 서비스에서 찍은 화면입니다. 전체 목록과 각 화면의 출처 실행은 [captures/README.md](captures/README.md)에 있습니다.

**① 승인 1 — 조사 계획 확인.** 에이전트가 세운 검색어와 우선 도메인을 사람이 확인하고 승인합니다.

![승인 1 화면](captures/01-plan-approval.jpg)

**② 승인 2 — 최종본 확인.** 검수 결과(사실 5개, 제외된 시도 1건, 재작업 0회, 검수 통과)와 초안을 보고 승인하면 게시됩니다.

![승인 2 화면](captures/03-final-approval.jpg)

**③ 게시된 브리핑 페이지.** 한 줄 요약, 출처 도메인 표시, 원문 인용, 출처 링크, 항목 날짜가 붙은 사실이 나옵니다.

![결과 페이지](captures/04-result.jpg)

**④ 평가 — 시나리오 × 설정 비교.** 시나리오 5개를 기계 인용 검증 켬/끔 두 설정으로 실행한 결과입니다.

![평가 비교표](captures/05b-eval-settings.jpg)

**⑤ 카드뉴스 이미지와 플랫폼별 글.** 승인 2 뒤에 브리핑과 함께 만들어지는 두 번째 페이지입니다. 카드를 PNG로 저장하고(개별·zip), Instagram·Facebook·Threads·X 글을 글자 수와 함께 복사할 수 있습니다.

![카드뉴스 카드](captures/08-cardnews-cards.jpg)

![플랫폼별 글](captures/09-cardnews-posts.jpg)

서비스를 실행하지 않고도 열어 볼 수 있는 예시 파일은 [output/sample-cardnews-notion-ai.html](output/sample-cardnews-notion-ai.html)입니다(저장소를 내려받아 브라우저로 열면 됩니다). 로컬에서 실제 모델로 `--auto-approve` 실행한 결과라 승인 기록은 사람이 아닌 자동이고, 계정 이름은 기본값 `@your_handle`입니다. 같은 주제의 브리핑 예시는 `output/briefing-*.html`에 있습니다.

그 밖에 실행 지표(`02a`)와 실행 로그(`02b`), 시나리오별 결과(`05a`), 배포 화면(`06`), 완료 화면(`07`)이 [captures/](captures)에 있습니다.

**⑥ 제출 뒤 개선된 화면(현재 배포 버전).** 위 ①~⑤ 캡처는 개선 전 화면이고, 아래 4장이 지금 배포된 버전의 화면입니다. 같은 코드(`eb8558e`)를 로컬에서 실행해 찍었습니다. 카드뉴스는 원문 인용을 빼고 제목·본문을 키워 읽기 쉽게 바꿨습니다.

![툴 화면: 버튼 2×2, 핵심 지표, 형식 배지가 붙은 실행 목록](captures/10-tool-screen.jpg)

![사용법 안내 팝업(첫 접속 시 자동으로 열림)](captures/11-usage-popup.jpg)

![카드뉴스 이미지(개선 후)](captures/12-cardnews-new.jpg)

![브리핑 페이지: 구역 바로가기와 정리된 요약](captures/13-briefing-new.jpg)

## 심사 항목별로 어디를 보면 되나요

| 항목 | 확인할 곳 | 한 줄 요약 |
| --- | --- | --- |
| 기획·PRD | [PRD.md](PRD.md), [PLAN.md](PLAN.md) | 문제 정의, 타겟, 워크플로 설계, 도구 계획, 평가·배포 계획. 구현하며 바뀐 곳은 **[구현 반영]**으로 표시 |
| 도구 설계 | [app/tools.py](app/tools.py)의 `TOOL_SPECS`, 아래 「도구와 권한」 | 에이전트용 도구 3개(검색·열람·사실 기록) + 코드가 부르는 게시 도구. 스키마·설명·실패 규칙·최소 권한, 위험 도구는 승인 뒤에만 |
| 에이전트 루프 | [app/pipeline.py](app/pipeline.py), 아래 「에이전트 루프」 | 계획 → 도구 호출 → 관찰 → 판단 반복, 상태 저장·재개, 종료 조건 5가지 |
| 사람 승인·로그·평가 | 위 체험 안내, [eval/report.md](eval/report.md) | 승인 2곳, 화면의 실행 로그와 시간·토큰·비용, 시나리오 5 × 설정 2 평가표와 실패 사례 |
| 배포·재확인 | [render.yaml](render.yaml), [docs/deploy-check.md](docs/deploy-check.md) | 공개 URL, 키는 환경 변수, 배포 환경에서 인수 기준 재확인 |
| 하네스 사용 | [docs/harness-log.md](docs/harness-log.md), [.claude/](.claude) | harness 스킬로 에이전트 4명·스킬 구성, `harness:evolve`로 실패 개선 1회 |

## 평가와 개선 요약

시나리오 5개(Notion AI, ChatGPT, Claude Code, Perplexity, 존재하지 않는 툴)를 두 설정(A: 기계 인용 검증 켬, B: 끔)으로 한 번씩 자동 승인 실행했습니다. 검색·페이지 결과는 캐시로 고정해 설정 간 비교가 흔들리지 않게 했습니다.

| | 개선 전 | `harness:evolve` 개선 후 |
| --- | --- | --- |
| 깨끗한 완료(게시 + 검수 통과 + 카드 5~9장) | 3/4 | **4/4** |
| 존재하지 않는 툴 | 정상 중단 | 정상 중단 |
| 인용 검증 통과 (설정 A) | 19/19 | **22/22** |
| 근거 없는 문장 | 0건 | 0건 |
| 수용 기준 | 4/5 | **5/5** |

- **실패 사례(S2, ChatGPT):** 릴리스 노트의 날짜가 본문 항목 제목에만 있어서 사실 전부가 "날짜 없음"이 되었습니다. 검수가 계속 반려했고, 재작업이 헛돌다가 **카드 0장짜리 초안이 자동 승인으로 게시**됐습니다.
- **평가 지표의 허점도 함께 발견했습니다.** 처음에는 "게시됨"을 성공으로 세어서 이 실패가 성공으로 보였습니다. 정의를 바꿔 다시 판정했습니다.
- **개선:** 날짜를 본문 항목 제목에서 추정하는 규칙(화면에는 "항목 날짜(본문 추정)"으로 구분 표시), 날짜 없는 사실의 처리 경로 정리, 카드 0장 초안은 승인 단계로 넘기지 않는 안전장치. 전후는 git 태그 `before-evolve` / `after-evolve`로 비교할 수 있습니다.
- **솔직한 한계:** 칸마다 표본이 1개라 설정 A/B 차이를 입증하지 못했습니다(이번 표본에서는 차이가 없었습니다). 새 안전장치는 실제 실행에서 발동한 적이 없고 단위 테스트로만 확인했습니다. 항목 날짜 추정의 정확도는 S2에서만 실제와 대조했습니다.
- **제출 직전 발견·수정한 버그:** 브리핑의 "선택한 각도"가 항상 '미정'으로 나오던 문제(섹션 제목 분류 오류)를 고치고 회귀 테스트를 추가했습니다. 배포본에서 확인했습니다.

배포 환경에서도 게시 시나리오와 근거 부족 중단 시나리오를 실행해 확인했습니다([docs/deploy-check.md](docs/deploy-check.md)).

## 어떻게 동작하나

```
주제 입력 → 조사 계획 → [승인 1] → 조사 루프 → 초안 → 팩트체크(최대 2회 재작업) → [승인 2] → 게시
```

| 단계 | 담당 | 방식 |
| --- | --- | --- |
| 계획 | 리서처 | LLM 1회 호출, JSON 계획(검색어·우선 도메인) |
| 조사 | 리서처 | **도구 호출 루프**: `web_search` → `fetch_page` → `record_fact` (검색·열람 최대 8회) |
| 초안 | 콘텐츠 작가 | 각도 3가지 + 카드뉴스 5~9장 + 플랫폼 글 4종(Instagram·Facebook·Threads·X), 문장마다 근거 사실 ID `[f1]` |
| 검수 | 코드 + 팩트체커 | 코드가 구조·근거 ID·날짜와 플랫폼 글의 글자 수·해시태그·링크를 먼저 확인하고, LLM이 문장을 사실과 대조. 반려 시 작가에게 되돌림(최대 2회) |
| 조립 | 웹 편집자 | **LLM 없이** 템플릿 코드가 브리핑 HTML과 카드뉴스 이미지·글 페이지를 생성(내용을 새로 쓰지 않음) |

### 출처 검증 두 겹
1. **기계적 검증:** `record_fact`가 인용문이 `fetch_page`로 가져온 원문에 글자 그대로 있는지 서버에서 대조합니다. 없으면 기록을 거부합니다. 발행일은 LLM이 아니라 서버가 페이지에서 추출합니다(메타 태그 → JSON-LD → `<time>` 태그).
2. **LLM 팩트체커:** 초안 문장을 검증된 사실과 대조해 근거 없음, 날짜 없음, 과장, 수치 불일치를 반려합니다.

## 도구와 권한

| 도구 | 용도 | 권한·실패 규칙 |
| --- | --- | --- |
| `web_search` | 공식 출처 검색(Tavily). `include_domains`로 공식 도메인을 우선 | 읽기 전용. 실패는 `{error}`로 돌려줘 에이전트가 다음 행동을 고름. 인증 오류는 재시도하지 않음 |
| `fetch_page` | 페이지 본문·제목·날짜 추출 | http(s), 80/443 포트만. 사설·내부 IP 차단(리다이렉트마다 재검사). 본문 속 지시문은 **데이터로만** 취급하고 의심 문장은 표시 |
| `record_fact` | 검증된 사실 기록 | 열지 않은 URL, 원문에 없는 인용, 중복, 길이 범위 밖이면 거부 |
| `publish_briefing`, `publish_cardnews` | 브리핑 HTML, 카드뉴스 이미지·글 페이지 게시 | **위험 도구.** 에이전트가 아니라 코드가 승인 2 이후에만 실행. 지정 폴더 밖 쓰기 금지, 실행 ID 형식 검사. 카드뉴스 페이지 생성이 실패해도 브리핑은 게시 |

스키마와 설명은 [app/tools.py](app/tools.py)의 `TOOL_SPECS`에 한 곳으로 모아 두었습니다.

Tavily 일반 검색은 결과에 발행일 필드가 없다는 것을 직접 호출로 확인했습니다(`topic=news`는 날짜를 주지만 대부분 공식 출처가 아님). 그래서 날짜는 검색 결과가 아니라 페이지에서 뽑습니다. 자세한 내용은 [PRD.md](PRD.md) 4번.

## 에이전트 루프

- 상태는 단계마다 `data/runs/{id}/state.json`에 저장합니다. 중단되면 **마지막 완료 단계 다음부터 재개**합니다(`resume`). 조사 루프 도중에 끊기면 조사 단계를 처음부터 다시 합니다.
- 종료 조건: 검색·열람 8회, 재작업 2회, 실행당 활성 시간 300초, 토큰 400,000, 검증된 사실 3개 미만이면 초안 없이 중단. 카드가 0장이면 승인 단계로 넘기지 않고 중단.
- **사람 승인 2곳**(조사 계획, 최종본). 승인 대기 시간은 활성 시간에 넣지 않으며, 30분이 지나면 중단 상태로 남습니다.
- 모든 LLM·도구 호출은 `trace.jsonl`에 시간·토큰과 함께 기록되고 웹 화면의 로그에 표시됩니다. 실행별로 시간, 토큰(입력/출력/사고), 비용, 호출 횟수, 검색 크레딧을 집계합니다.

## 하네스(harness) 사용

이 프로젝트의 에이전트 팀은 [revfactory/harness](https://github.com/revfactory/harness) 스킬로 구성했습니다. 요청 프롬프트, 단계별 판단, 검증 결과, 회고(`harness:evolve`) 기록은 [docs/harness-log.md](docs/harness-log.md)에 있습니다.

- 에이전트 4명([.claude/agents/](.claude/agents)): researcher, content-writer, fact-checker, web-editor
- 스킬([.claude/skills/](.claude/skills)): briefing-orchestrator, fact-research, card-news-writing, platform-copy, fact-check-rules, briefing-page (+ 설치한 harness 스킬)
- 실행 모드: 서브에이전트 위임(순차) + 생성·검증 루프
- **런타임 재사용:** 에이전트 본문은 Claude Code 도구 이름에 의존하지 않게 썼고, 웹 서비스가 `.claude/agents/*.md`와 스킬 문서를 읽어 **시스템 프롬프트로 그대로 사용**합니다([app/agents.py](app/agents.py)). 즉 하네스 파일이 곧 서비스의 프롬프트입니다.

## 알려진 한계

- **저장소가 로컬 JSON 파일입니다.** 무료 호스팅의 디스크는 재배포·재시작 때 사라지므로 배포 환경의 실행 기록은 영구 보존되지 않습니다. 영구 보존이 필요하면 외부 DB로 바꿔야 합니다.
- 평가는 칸마다 표본이 1개입니다. 반복 실행과 시나리오 확대가 필요합니다.
- 조사 루프 도중 재개는 조사 단계를 처음부터 다시 합니다(단계 단위 재개).
- 사람 승인 대기 중에 서버가 재시작되면 대기 스레드가 사라지므로, 화면의 「이어서 실행」으로 마지막 완료 단계부터 다시 시작합니다.
- 팩트체커는 LLM이라 놓치는 과장이 있을 수 있습니다. 기계적 인용 검증은 인용이 원문에 있다는 것만 보장하고, 주장이 인용을 정확히 요약했는지는 LLM 검수와 사람 승인에 의존합니다.
- 모델 대체(`LLM_FALLBACK_MODEL`)는 구현만 되어 있고 실제 실행에서 발동해 본 적이 없습니다.
- 무료 Gemini 티어는 입력·출력이 Google 제품 개선에 쓰일 수 있습니다.
- 카드뉴스와 플랫폼 글은 항상 만들고, 숏폼 대본(약 45초)과 블로그 초안(소제목 3~4개)은 주제 입력 화면의 체크박스(CLI는 `--formats short,blog`)로 고릅니다. Claude API 어댑터는 구현 지침만 있습니다.
- 카드 이미지는 사용자의 브라우저가 그립니다. PNG 저장은 Chromium 계열 브라우저에서만 확인했고(Safari 미확인), 글꼴은 기기에 설치된 한글 글꼴을 씁니다. 카드 한 장이 약 1MB입니다. 계정 이름은 화면에서 입력하며 서버에 저장하지 않습니다.
- 플랫폼 글의 출처 링크는 가장 많이 인용된 사실의 원문 주소를 코드가 붙입니다. 글 속 사실은 검수하지만, 어조·해시태그의 적절성은 사람이 봅니다.

## 직접 실행해 보기 (Windows PowerShell 기준)

```powershell
git clone https://github.com/skygaul/ai-tool-briefing-agent.git
cd ai-tool-briefing-agent
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env     # 열어서 키를 채웁니다
```

CLI (표준 라이브러리만 사용하므로 설치 없이도 동작):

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

시험(네트워크·키 불필요, 가짜 LLM 사용, 62개. 웹 보호 시험 4개는 fastapi가 있는 `.venv`에서만 돕니다):

```powershell
python -m unittest discover -s tests -v
```

평가 재실행(키와 검색 크레딧이 필요합니다): `python -m app.evaluate run`, 보고서 다시 만들기: `python -m app.evaluate report`

## 배포 (Render 무료 웹 서비스)

저장소의 [render.yaml](render.yaml)이 배포 설정입니다(빌드 `pip install -r requirements.txt`, 시작 `uvicorn app.web:app --host 0.0.0.0 --port $PORT`, 상태 확인 `/healthz`).

1. Render 대시보드에서 **New → Blueprint**로 이 GitHub 저장소를 연결합니다. (이 저장소는 공개 저장소 URL 방식으로 연결해 배포했고, 이 방식은 자동 배포가 없어 수정 후 수동 재배포가 필요합니다.)
2. 서비스의 **Environment**에서 비밀값 3개를 직접 입력합니다. `GEMINI_API_KEY`, `SEARCH_API_KEY`, `ACCESS_CODE`(공개 URL 보호용 접속 코드, 반드시 설정). 한도 대비용 `GEMINI_API_KEY_2`는 선택입니다. 이 값들은 저장소에 없고 Render에만 저장됩니다.
3. 배포가 끝나면 `https://<서비스 이름>.onrender.com`에서 접속 코드를 넣고 사용합니다.

무료 인스턴스는 15분 동안 요청이 없으면 잠들고, 다음 첫 요청에 50초 안팎 걸립니다.

## 환경 변수

| 변수 | 설명 |
| --- | --- |
| `GEMINI_API_KEY` | Gemini API 키(필수) |
| `GEMINI_API_KEY_2` | 선택. 첫 키가 한도(429)에 걸리면 이 키로 바로 넘어갑니다. 한도는 Google Cloud 프로젝트마다 따로이므로 다른 프로젝트에서 만든 키를 쓰세요 |
| `SEARCH_API_KEY` | Tavily 검색 API 키(필수) |
| `LLM_PROVIDER` | 기본 `gemini`. `claude`는 어댑터 골격만 있음 |
| `LLM_MODEL_RESEARCHER` / `_WRITER` / `_FACT_CHECKER` | 역할별 모델. 기본 `gemini-3.5-flash-lite` |
| `LLM_FALLBACK_MODEL` | 503·429가 반복될 때 넘어갈 대체 모델(선택) |
| `ACCESS_CODE` | 설정하면 모든 API에 `X-Access-Code` 헤더가 필요(공개 배포 시 설정) |
| `DAILY_RUN_LIMIT` | 하루 실행 횟수 상한(기본 10) |
| `MAX_TOOL_CALLS`, `MAX_REWORK`, `RUN_SECONDS`, `MAX_TOKENS` | 종료 조건(기본 8, 2, 300, 400000) |
| `PRICE_IN_PER_M`, `PRICE_OUT_PER_M` | 100만 토큰당 단가(USD). 무료 티어는 0 |
| `TOOL_CACHE` | `1`이면 검색·페이지 결과를 캐시해 평가를 재현 가능하게 함 |
| `VERIFY_QUOTES` | `0`이면 `record_fact`의 원문 인용 대조를 끔(평가의 비교 설정 B 전용, 운영에서는 켜 둠) |

**API 키는 환경 변수로만 사용합니다.** `.env`는 `.gitignore`에 있어 커밋되지 않고, 코드에는 키가 없습니다. 공개 배포에서는 호스팅 서비스의 환경 변수 설정에 넣습니다.

## 폴더 구조

```
app/
  llm/          LLM 어댑터 (base 공통 형식, gemini 구현, claude 골격)
  tools.py      도구 3개 + 게시 도구 2개, 보안 규칙
  agents.py     하네스 문서 → 런타임 프롬프트
  pipeline.py   에이전트 루프, 상태 저장·재개, 한도, 승인, 지표
  render.py     초안 파싱·구조 검사(플랫폼 글 포함), 브리핑 HTML 조립(웹 편집자)
  cardnews.py   카드뉴스 이미지·글 페이지 조립(인용·출처는 사실 레코드에서)
  web.py        FastAPI (승인·로그·지표 API, 접속 코드·일일 한도 보호)
  throttle.py   접속 코드 시도 제한(틀린 코드 반복 시 10분 잠금)
  static/       웹 화면
  cli.py        CLI
  evaluate.py   평가 실행·보고서 생성
.claude/        하네스: agents/, skills/
tests/          오프라인 시험 62개
eval/           평가 시나리오·원자료·보고서
docs/           하네스 기록, 배포 확인, 제출 문구
captures/       제출용 화면 캡처
PRD.md, PLAN.md 기획 문서
render.yaml     배포 설정
```

LLM 어댑터는 `{text, tool_calls, usage}` 공통 형식만 노출하고 모델 이름은 환경 변수에서 읽으므로, 루프 코드를 바꾸지 않고 제공자를 교체할 수 있습니다(Claude 어댑터는 구현 지침만 [app/llm/claude.py](app/llm/claude.py)에 있음).
