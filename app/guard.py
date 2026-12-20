"""Limits for a public demo: everything is one shared queue, so the limits are global rather than per visitor."""
import time
from collections import deque

from fastapi import HTTPException

COOLDOWN = {"run": 15.0, "demo": 5.0, "reset": 2.0, "fixtures": 2.0, "samples": 2.0, "redrive": 2.0, "kill": 0.8}
BURST, WINDOW = 40, 10.0
_last: dict[str, float] = {}
_recent: deque[float] = deque()


def limit(action: str) -> None:
    now = time.monotonic()
    while _recent and now - _recent[0] > WINDOW:
        _recent.popleft()
    wait = COOLDOWN.get(action, 0) - (now - _last.get(action, -1e9))
    if wait > 0 or len(_recent) >= BURST:
        wait = max(wait, WINDOW - (now - _recent[0]) if len(_recent) >= BURST else 0)
        raise HTTPException(429, f"slow down, try again in {int(wait) + 1}s", {"Retry-After": str(int(wait) + 1)})
    _last[action] = now
    _recent.append(now)
