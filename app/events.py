import asyncio
import json
import time


MAX_SUBSCRIBERS = 100


class Bus:
    def __init__(self) -> None:
        self.subs: set[asyncio.Queue] = set()

    def full(self) -> bool:
        return len(self.subs) >= MAX_SUBSCRIBERS

    def publish(self, kind: str, **data) -> None:
        msg = json.dumps({"kind": kind, "t": round(time.time(), 3), **data})
        for q in list(self.subs):
            if q.qsize() < 2000:
                q.put_nowait(msg)

    async def stream(self):
        q: asyncio.Queue = asyncio.Queue()
        self.subs.add(q)
        try:
            while True:
                try:
                    yield f"data: {await asyncio.wait_for(q.get(), 15)}\n\n"
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            self.subs.discard(q)


bus = Bus()
