---
name: fact-check-rules
description: "카드뉴스 초안과 각도 요약을 사실 목록의 원문 인용과 대조해 통과·반려를 판정하는 규칙과 판정 JSON 형식. 근거 없음, 날짜 없음, 과장, 수치 불일치를 반려 사유로 정하고 누구에게 되돌릴지 정한다. 팩트체커가 검수할 때 사용한다. 맞춤법이나 문체 교정에는 사용하지 않는다."
---

# 팩트체크 규칙

## 왜 이렇게 하는가
작성자는 자기 글의 빈틈을 못 본다. 검수자는 글이 얼마나 좋은지가 아니라 **글의 문장이 근거에서 나왔는지**만 본다. 판정이 일정해야 같은 초안에 같은 결과가 나오고, 반려가 고치는 사람에게 도움이 된다.

## 검수 순서
1. 초안에서 사실을 말하는 문장을 모두 뽑는다.
2. 문장마다 붙은 근거 사실 ID가 있는지 본다. 없으면 `no_basis`.
3. 그 ID의 사실 레코드를 읽는다. `quote_verified`가 거짓이면 `unverified_quote`.
4. `published`가 `null`이면 `missing_date`. 날짜가 있어도 주제 대비 오래됐다고 판단되면 `stale` (기준: 발행 후 6개월을 넘으면서 현재 상태를 말하는 문장).
5. 문장 내용이 `quote`가 실제로 말하는 범위를 넘으면 `overclaim`. 수치·이름·날짜가 다르면 `mismatch`.
6. 출처끼리 충돌하는데 한쪽만 쓴 문장은 `conflict`.

## 플랫폼 글도 같은 기준으로 본다
`# 플랫폼 글`의 사실 문장도 카드와 똑같이 근거 ID와 인용을 대조한다. `where`에는 `플랫폼 글 Instagram`처럼 적는다.
- 해시태그, 질문, 행동 유도 문장은 사실 문장이 아니므로 근거 ID가 없어도 된다. 다만 해시태그가 사실이 아닌 주장을 담으면(예: `#세계최초`) `overclaim`이다.
- 링크는 작가가 쓰지 않는다. 글에 링크가 있으면 `no_basis`로 반려한다.
- 글자 수, 해시태그 개수, 근거 ID 존재 여부는 코드가 먼저 확인해 `코드가 미리 찾은 문제`로 준다. 그 항목은 다시 판정하지 않는다.

## 판정 형식
```json
{
  "verdict": "pass | reject",
  "round": 1,
  "checked_sentences": 14,
  "issues": [
    {
      "where": "카드 3 본문",
      "sentence": "문제가 된 문장 그대로",
      "type": "no_basis | unverified_quote | missing_date | stale | overclaim | mismatch | conflict",
      "detail": "왜 문제인지, 근거 인용이 실제로 말하는 것",
      "route_to": "writer | researcher"
    }
  ],
  "unchecked": []
}
```

- `issues`가 하나라도 있으면 `verdict`는 `reject`다.
- 판단이 서지 않는 문장은 통과시키지 않고 `issues`에 넣는다 (`detail`에 "불확실"이라고 쓴다).

## 되돌릴 대상
- 표현을 줄이거나 삭제하면 해결되는 문제 (`overclaim`, `mismatch`, `no_basis`) → `writer`
- 사실 자체가 부족하거나 날짜·인용이 문제인 경우 (`missing_date`, `stale`, `unverified_quote`, `conflict`) → `researcher`
- 단, `missing_date`는 날짜가 확인된 사실이 3개 이상 남아 있으면 `writer`가 그 문장을 삭제하거나 다른 사실로 바꾸면 된다. 날짜가 확인된 사실이 3개 미만이면 삭제할 근거조차 남지 않으므로 `researcher`에게 되돌린다. 이유: 작가는 날짜를 만들어 낼 수 없어서, 근거가 모자란 채 작가에게만 되돌리면 재작업이 반복돼도 해결되지 않는다.

## 반복 한도
재작업은 최대 2회다. 2회 뒤에도 반려가 남으면 `verdict`를 `reject`로 두고, 남은 `issues`를 사람에게 보여 주도록 보고한다. 사람이 승인 단계에서 그 문장을 빼거나 직접 고친다.

## 통과 기준
`issues`가 비어 있고 `unchecked`도 비어 있을 때만 `pass`다.
