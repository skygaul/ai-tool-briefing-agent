## 하네스: AI·생산성 툴 콘텐츠 브리핑

**목표:** AI·생산성 툴 주제 하나를 조사·요약·검수해 출처가 검증된 브리핑 페이지와 카드뉴스 초안을 만든다.

**호출 조건:** 툴 브리핑, 콘텐츠 소재 조사, 카드뉴스 초안 관련 작업을 요청받으면 `briefing-orchestrator` 스킬을 사용한다. 단순 질문에는 직접 답해도 된다.

**변경 이력:**
| 날짜 | 변경 내용 | 대상 | 사유 |
| --- | --- | --- | --- |
| 2026-12-14 | Harness v2로 처음 구성 | 전체 | - |
| 2026-12-14 | 날짜 규칙에 항목 날짜(인용문 앞 날짜 제목) 추정 추가, 릴리스 노트는 날짜 제목 아래 문장을 인용하도록 안내 | skills/fact-research, agents/researcher, app/tools.py | 평가 S2: 날짜가 본문 항목 제목에만 있는 페이지에서 사실 전부 published=null |
| 2026-12-14 | 날짜 없는 사실 라우팅을 문서와 일치(날짜 확인 3개 미만이면 researcher), 날짜 확인 사실 3개 미만이면 보강 조사 후 중단, 작가는 날짜 있는 사실만 받음, 재작업에서도 카드 형식 유지, 카드 0장 초안은 승인 단계로 넘기지 않음 | skills/fact-check-rules, skills/card-news-writing, app/pipeline.py, app/render.py, app/agents.py | 평가 S2: 문서(missing_date→researcher)와 코드(→writer) 불일치로 재작업이 헛돌고 카드 0장 초안이 게시됨 |
| 2026-12-14 | 브리핑 페이지 템플릿과 서비스 화면을 블루 + 크림 종이 디자인으로 변경(내용·플레이스홀더·클래스 이름은 그대로, 카드 래퍼 `.cards`·머리말 `header`·요약 `.lead` 추가), 접속 코드 입력란을 라벨과 함께 항상 보이게 함 | skills/briefing-page/assets/briefing-template.html, app/static/index.html | 디자인 시안 확정(캔버스), 심사 전 반영 요청 |
| 2026-12-14 | 브리핑 페이지에 `<meta>` CSP 추가(blob: 로 열면 응답 헤더가 사라짐), state.json·facts.json·draft.md·결과 HTML을 임시 파일 후 교체(원자적 쓰기), 쓰는 중인 trace 마지막 줄은 다음 폴링으로 미룸 | skills/briefing-page/assets/briefing-template.html, app/tools.py, app/pipeline.py, app/web.py | 검토에서 발견: 2초 폴링이 쓰다 만 파일을 읽을 수 있음, 보안 헤더가 blob 페이지에 적용되지 않음 |
| 2026-12-14 | 본문 추출에서 `<span data-as="p">`·role·display:block 요소와 dl/dt/dd 등을 문단으로 취급 | app/tools.py, tests/test_offline.py | 코드 검토: 문서 사이트에서 앞뒤 문단 글자가 공백 없이 이어 붙어 인용문이 원문과 다르게 읽힘(실제 Perplexity 변경 이력 페이지로 재현) |
| 2026-12-14 | 카드뉴스를 이미지(PNG)와 플랫폼별 글(Instagram·Facebook·Threads·X)까지 만들도록 확장: 새 스킬 `platform-copy`, 카드 형식에 `강조:` 줄 추가, 초안에 `# 플랫폼 글` 절 추가(글자 수·해시태그·링크·근거 ID를 코드가 검사), 카드 이미지 페이지 템플릿(다크 브리프, 버터 옐로 포인트) | skills/platform-copy, skills/card-news-writing, skills/fact-check-rules, skills/briefing-page, agents/content-writer·fact-checker·web-editor, app/cardnews.py, app/render.py, app/agents.py, app/pipeline.py, app/web.py | 사용자 요청: 카드뉴스 실제 이미지와 플랫폼별 텍스트까지 한 번에 받기(레퍼런스: 모두연 카드뉴스 예시, 영상 카드 디자인) |
| 2026-12-14 | 숏폼 대본(약 45초, 장면 4~6개)과 블로그 초안(소제목 3~4개, 약 2,000자, 각주·출처 목록은 코드가 생성)을 선택 형식으로 추가: 새 스킬 `short-form-script`·`blog-writing`, 초안에 `# 숏폼 대본`·`# 블로그 초안` 절, 분량·장면·소제목·근거 ID·링크·과장 단어를 코드가 검사, 요청한 형식만 작가 프롬프트에 포함, 입력 화면 체크박스 | skills/short-form-script, skills/blog-writing, skills/fact-check-rules, agents/content-writer·fact-checker, app/formats.py, app/render.py, app/agents.py, app/pipeline.py, app/cardnews.py, app/web.py, app/cli.py, app/static/index.html | 사용자 요청: PRD 범위 밖이던 숏폼·블로그 확장(추천값: 숏폼 45초, 블로그 2,000자, 형식 선택, 숏폼 먼저) |
| 2026-12-14 | 블로그 초안을 네이버 블로그 템플릿 구조(서두·번호 소제목 3개·FAQ·3줄 요약·태그)로 변경, 사진 자리·출처·확인일·공감 문구는 코드가 붙이고 각주 번호는 폐지, 서두 인사·예고, 직접 써 본 경험 표현, 굵게 표시·FAQ·요약·태그 개수를 코드가 검사 | skills/blog-writing, app/formats.py, app/agents.py, app/cardnews.py, tests/test_offline.py | 사용자가 준 네이버 블로그 템플릿과 예시 반영(제휴 문구·바로가기 링크·함께 보면 좋은 글은 사용자 정보라 자리 표시만 둠) |
| 2026-12-14 | 모든 산출물을 한국어로: 리서처·작가·팩트체커 런타임 프롬프트에 한글 규칙 추가, `record_fact`가 한자·중국어·일본어 글자가 있거나 한글 없는 긴 영어 claim을 거부, 초안에 한자·가나가 있으면 코드가 반려. 카드뉴스 페이지에서 숏폼·블로그 절 제거(별도 창으로만 열람), 별도 창 텍스트 폭 2배, 승인 카드를 상단 카드와 실행 지표 사이로 이동, 실행 화면의 숏폼·블로그 카드 제거 | app/agents.py, app/tools.py, app/render.py, app/cardnews.py, app/formats.py, app/static/index.html, tests/test_offline.py | 사용자 피드백: nano banana 3 브리핑 페이지의 사실 문장이 중국어로 나옴(영어 원문을 모델이 중국어로 요약), 화면 구성 정리 |
| 2026-12-14 | 브리핑 한 줄 요약은 작가의 선택 이유 문장 대신 고른 각도 이름과 한 줄 요약만 쓰고(모호하면 생략), 쓰지 못한 내용이 "없음"이면 주의할 점에서 숨김, 같은 출처 페이지의 사실을 출처 목록에서 한 줄로 묶음(사실 ID 링크 유지), 과장 단어 검사를 카드·각도 이름·플랫폼 글로 확대 | skills/card-news-writing, app/render.py, tests/test_offline.py | 화면 검토: 요약에 작가 메모가 노출, 출처 목록 중복, 카드 각도 이름에 '혁신'이 통과 |