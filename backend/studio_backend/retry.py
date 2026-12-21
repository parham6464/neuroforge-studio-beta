"""Bounded model-request recovery inspired by DeepSeek Harness.

The harness records each failed attempt and retries transient model failures
with bounded backoff. Studio adopts that idea independently for its own
Python backend: by default a dropped model connection is retried up to 30
times inside a 10 minute budget, then the request fails cleanly. Auth,
quota and invalid-request failures are never retried.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

TRANSIENT_HTTP_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524}


@dataclass(frozen=True)
class RetryPolicy:
    max_retries: int = 30
    base_delay: float = 1.0
    max_delay: float = 20.0
    deadline_seconds: float = 600.0
    jitter_ratio: float = 0.0

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> RetryPolicy:
        import os

        source = env if env is not None else os.environ

        def number(name: str, default: float) -> float:
            try:
                return float(source.get(name, default))
            except (TypeError, ValueError):
                return default

        return cls(
            max_retries=max(0, int(number("STUDIO_MODEL_MAX_RETRIES", 30))),
            base_delay=max(0.0, number("STUDIO_RETRY_BASE_DELAY", 1.0)),
            max_delay=max(0.0, number("STUDIO_RETRY_MAX_DELAY", 20.0)),
            deadline_seconds=max(1.0, number("STUDIO_RETRY_DEADLINE", 600.0)),
        )

    def delay_for(self, retry_number: int) -> float:
        """Exponential backoff: 1, 2, 4, 8, 16, 20, 20, ... seconds."""
        if self.base_delay <= 0:
            return 0.0
        raw = self.base_delay * (2 ** max(0, retry_number - 1))
        return float(min(self.max_delay, raw))


def is_retryable_http(status: int | None) -> bool:
    return status is None or status in TRANSIENT_HTTP_STATUSES or status >= 500


def call_with_retry(
    fn: Callable[[int], Any],
    *,
    policy: RetryPolicy | None = None,
    is_success: Callable[[Any], bool],
    is_retryable: Callable[[Any], bool],
    on_retry: Callable[[int, float, Any], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Any:
    """Run ``fn(attempt)`` with bounded retries.

    ``attempt`` is zero-based. ``on_retry`` is called with the one-based retry
    number, the delay that is about to be awaited, and the failed result.
    """
    policy = policy or RetryPolicy()
    started = clock()
    attempt = 0
    result: Any = None
    while True:
        result = fn(attempt)
        if is_success(result) or not is_retryable(result):
            return result
        if attempt >= policy.max_retries:
            return result
        elapsed = clock() - started
        remaining = policy.deadline_seconds - elapsed
        if remaining <= 0:
            return result
        retry_number = attempt + 1
        delay = min(policy.delay_for(retry_number), max(0.0, remaining))
        attempt += 1
        if on_retry:
            on_retry(retry_number, delay, result)
        if delay > 0:
            sleep(delay)
