from __future__ import annotations

import time
from collections.abc import Callable


class DeadlineExceeded(Exception):
    def __init__(self) -> None:
        super().__init__("deadline exceeded")


class DeadlineBudget:
    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.started_at = clock()
        self.deadline_at = self.started_at + seconds
        self._clock = clock

    def check(self) -> None:
        if self._clock() >= self.deadline_at:
            raise DeadlineExceeded()
