"""접속 코드 시도 제한: 틀린 코드가 짧은 시간에 반복되면 그 뒤의 시도를 막는다.

- 키(요청자)별 한도와 서비스 전체 한도를 함께 쓴다. 프록시 뒤에서는 요청자 주소를 믿기 어려워
  (헤더 위조), 요청자별 한도만으로는 우회될 수 있기 때문이다. 전체 한도가 시도 속도의 상한이 된다.
- 잠긴 동안에는 맞는 코드도 거부한다. 맞는 코드를 통과시키면 잠금이 추측을 막지 못한다.
- 코드를 아직 입력하지 않은 요청(빈 헤더)은 실패로 세지 않는다. 화면이 열릴 때마다 그런 요청이 간다.
"""
from __future__ import annotations

import threading
import time
from collections import deque


class FailureLimiter:
    def __init__(self, per_key: int = 10, overall: int = 100, window: float = 600.0, clock=time.monotonic):
        self.per_key, self.overall, self.window, self.clock = per_key, overall, window, clock
        self._by_key: dict[str, deque] = {}
        self._all: deque = deque()
        self._lock = threading.Lock()

    def _trim(self, q: deque, now: float) -> None:
        while q and now - q[0] > self.window:
            q.popleft()

    def blocked(self, key: str) -> bool:
        """이 요청자(또는 서비스 전체)가 지금 잠겨 있으면 True."""
        now = self.clock()
        with self._lock:
            self._trim(self._all, now)
            q = self._by_key.get(key)
            if q is not None:
                self._trim(q, now)
                if not q:
                    del self._by_key[key]
                    q = None
            return len(self._all) >= self.overall or (q is not None and len(q) >= self.per_key)

    def fail(self, key: str) -> None:
        now = self.clock()
        with self._lock:
            self._all.append(now)
            self._by_key.setdefault(key, deque()).append(now)
            if len(self._by_key) > 1000:  # 메모리 보호: 오래된 키부터 정리
                for k in [k for k, v in self._by_key.items() if not v or now - v[-1] > self.window]:
                    self._by_key.pop(k, None)
