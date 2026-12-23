import asyncio
import random
import time

from . import db, extract_llm, extract_local, extract_rules, header, resolve, validate
from .clean import to_text
from .events import bus
from .extract_llm import ExtractError
from .models import Job

LEASE_S = 6.0
MAX_ATTEMPTS = 3


class Settings:
    extractor = "rules"
    chaos = 0.0
    pace = 0.35


settings = Settings()
stats = {"retries": 0, "recovered": 0}
forced_failures: dict[str, int] = {}


async def run_extractor(post) -> tuple[Job, dict]:
    if forced_failures.get(post.id, 0) > 0:
        forced_failures[post.id] -= 1
        raise ExtractError("simulated timeout (demo)")
    if settings.chaos and random.random() < settings.chaos:
        await asyncio.sleep(0.4)
        raise ExtractError("simulated timeout (chaos)")
    if settings.extractor == "claude":
        return await extract_llm.extract(post)
    if settings.extractor == "local":
        return await extract_local.extract(post)
    return extract_rules.extract(post), {"in": 0, "out": 0, "usd": 0.0}


def headline(post) -> str:
    if post.title_hint:
        return post.title_hint
    text = to_text(post.text)
    company, title = header.parse(text)
    return " · ".join(x for x in (company, title) if x) or text.split("\n")[0][:90]


async def process(task: dict, worker: str) -> None:
    pid = task["post_id"]
    post = db.get_post(pid)
    if post is None:
        return
    timings: dict[str, int] = {}
    title = headline(post)

    def stage(name: str, **extra):
        pool.stage[worker] = name
        bus.publish("stage", **{"post": pid, "worker": worker, "stage": name, "source": post.source,
                                "title": title, **extra})

    async def timed(name: str, coro_or_fn):
        wait = settings.pace * (1.5 if name == "extract" and settings.extractor == "rules" else 0.4)
        stage(name, ms=round(wait * 1000))
        t = time.perf_counter()
        out = await coro_or_fn if asyncio.iscoroutine(coro_or_fn) else coro_or_fn()
        timings[name] = round((time.perf_counter() - t) * 1000)
        await asyncio.sleep(wait)
        return out

    post.text = await timed("clean", lambda: to_text(post.text))
    db.q("UPDATE posts SET text=? WHERE id=?", (post.text, pid))
    original = db.original_of(pid)
    if original:
        db.save_result(pid, None, [], {}, timings, settings.extractor, worker, dup_of=original)
        if db.finish(pid, worker, status="done", error=None):
            stage("done", exact_dup_of=original)
        return
    try:
        job, usage = await timed("extract", run_extractor(post))
    except ExtractError as e:
        attempts = task["attempts"] + 1
        if attempts >= MAX_ATTEMPTS:
            if db.finish(pid, worker, status="dead", attempts=attempts, error=str(e)):
                stage("dead", error=str(e), attempts=attempts)
        else:
            delay = 2 ** attempts
            if db.finish(pid, worker, status="retry", attempts=attempts, error=str(e), next_run_at=time.time() + delay):
                stats["retries"] += 1
                stage("retry", error=str(e), attempts=attempts, delay=delay)
        return
    checks = await timed("validate", lambda: validate.check(job, post))
    company = resolve.norm_company(job.company)
    others = [(r["post_id"], r["source"], other) for r in db.results() if r["job"] and company and r["post_id"] != pid
              and resolve.norm_company((other := Job.model_validate_json(r["job"])).company) == company]
    pairs = await timed("resolve", lambda: [{"with": o[0], "source": o[1], **resolve.score(job, o[2])} for o in others])
    db.save_result(pid, job, checks, usage, timings, settings.extractor, worker)
    await timed("store", lambda: None)
    if not db.finish(pid, worker, status="done", error=None):
        return
    stage("done", company=job.company, job_title=job.title, usd=usage.get("usd", 0),
          matches=[p for p in pairs if p["score"] >= resolve.THRESHOLD])


async def heartbeat(pid: str, worker: str) -> None:
    while True:
        await asyncio.sleep(LEASE_S / 3)
        db.renew(pid, worker, LEASE_S)


class Pool:
    def __init__(self) -> None:
        self.tasks: dict[str, asyncio.Task] = {}
        self.size = 4
        self.holding: dict[str, str] = {}
        self.stage: dict[str, str] = {}

    def start(self, size: int | None = None) -> None:
        if size:
            self.size = max(1, min(8, size))
        for name in list(self.tasks):
            if int(name[1:]) > self.size:
                self.tasks.pop(name).cancel()
                self.holding.pop(name, None)
        for i in range(1, self.size + 1):
            name = f"w{i}"
            if name not in self.tasks or self.tasks[name].done():
                self.tasks[name] = asyncio.create_task(self.loop(name))
                bus.publish("worker", worker=name, state="up")

    async def loop(self, name: str) -> None:
        while True:
            task = await asyncio.to_thread(db.claim, name, LEASE_S)
            if task is None:
                await asyncio.sleep(0.25)
                continue
            self.holding[name] = task["post_id"]
            if task["recovered_from"]:
                stats["recovered"] += 1
                bus.publish("recovered", post=task["post_id"], worker=name, dead_worker=task["recovered_from"])
            if task["attempts"] >= MAX_ATTEMPTS:
                error = f"gave up after {task['attempts']} tries, the last worker died holding it"
                db.finish(task["post_id"], name, status="dead", error=error)
                bus.publish("stage", post=task["post_id"], worker=name, stage="dead", error=error,
                            attempts=task["attempts"])
                self.holding.pop(name, None)
                continue
            beat = asyncio.create_task(heartbeat(task["post_id"], name))
            try:
                await process(task, name)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # a bug in one post must not kill the worker
                db.finish(task["post_id"], name, status="dead", error=f"{type(e).__name__}: {e}")
                bus.publish("stage", post=task["post_id"], worker=name, stage="dead", error=str(e)[:200])
            finally:
                beat.cancel()
            self.holding.pop(name, None)
            self.stage.pop(name, None)

    def kill(self, name: str) -> bool:
        t = self.tasks.get(name)
        if not t or t.done():
            return False
        t.cancel()
        bus.publish("worker", worker=name, state="killed", post=self.holding.pop(name, None),
                    stage=self.stage.pop(name, None), lease_s=LEASE_S, back_in=LEASE_S + 2)
        asyncio.get_running_loop().call_later(LEASE_S + 2, self.start)
        return True

    def stop(self) -> None:
        for t in self.tasks.values():
            t.cancel()
        self.tasks.clear()
        self.holding.clear()
        self.stage.clear()


pool = Pool()
