"""The scripted "Play demo" run: bundled posts, two forced failures, one killed worker. Works offline."""
import asyncio
import json
import os

from . import db
from .events import bus
from .models import RawPost
from .workers import forced_failures, pool, settings, stats

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "data", "samples.json")
FLAKY, BROKEN = "s-gh-2", "s-lv-2"
_task: asyncio.Task | None = None


def samples(source: str | None = None) -> list[RawPost]:
    with open(SAMPLES) as f:
        return [RawPost(**p) for p in json.load(f) if source in (None, p["source"])]


async def ingest(posts: list[RawPost], gap: float = 0.05) -> None:
    for p in posts:
        if db.add_post(p):
            bus.publish("fetched", post=p.id, source=p.source, title=p.title_hint or p.text[:60])
            await asyncio.sleep(gap)


def wipe() -> None:
    pool.stop()
    db.reset()
    forced_failures.clear()
    stats.update(retries=0, recovered=0)
    bus.publish("reset")
    pool.start()


def running() -> bool:
    return _task is not None and not _task.done()


def say(step: str, text: str) -> None:
    bus.publish("demo", step=step, text=text)


async def _until(ready, timeout: float) -> bool:
    for _ in range(int(timeout / 0.1)):
        if ready():
            return True
        await asyncio.sleep(0.1)
    return False


def _busy() -> int:
    return db.q("SELECT COUNT(*) n FROM tasks WHERE status IN ('queued','running','retry')")[0]["n"]


async def _script() -> None:
    before = (settings.extractor, settings.chaos, settings.pace, pool.size)
    try:
        settings.extractor, settings.chaos, settings.pace, pool.size = "rules", 0.0, 0.9, 4
        wipe()
        forced_failures.update({FLAKY: 1, BROKEN: 3})
        posts = samples()
        say("feed", "Posts arrive from four sites in four formats")
        await ingest(posts[:9], 0.3)
        say("retry", "One extraction times out and is retried, another fails every time")
        await asyncio.sleep(1.5)
        await ingest(posts[9:], 0.3)
        extracting = lambda: next((w for w, s in pool.stage.items() if s == "extract"), None)
        if await _until(extracting, 10):
            worker = extracting()
            say("kill", f"Killing {worker} while it holds a post")
            pool.kill(worker)
            await _until(lambda: stats["recovered"] > 0, 15)
            say("recover", "Its lease ran out, so another worker took the post over")
        await _until(lambda: not _busy(), 60)
        say("done", "Done: repeat posts are merged, the broken one waits in the dead letter list")
    finally:
        forced_failures.clear()
        settings.extractor, settings.chaos, settings.pace = before[:3]
        pool.start(before[3])
        bus.publish("settings")


def play() -> None:
    global _task
    if not running():
        _task = asyncio.create_task(_script())
