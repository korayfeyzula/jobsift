import asyncio
import json
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, demo, evals, resolve
from .events import bus
from .guard import limit
from .models import Job, RawPost
from .sources import SOURCES
from .workers import pool, settings, stats

WEB = os.path.join(os.path.dirname(__file__), "..", "web")
_eval_cache: dict[str, dict] = {}
_eval_lock = asyncio.Lock()
_cluster_cache: tuple[int, list[dict]] = (-1, [])
_background: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool.start()
    yield
    pool.stop()


app = FastAPI(title="jobsift", lifespan=lifespan)


class RunIn(BaseModel):
    sources: list[str] = Field(["greenhouse", "remoteok", "hn"], max_length=8)
    limit: int = 8


class SettingsIn(BaseModel):
    extractor: str | None = None
    chaos: float | None = None
    workers: int | None = None
    pace: float | None = None


def _cancel_fetches() -> None:
    for t in _background:
        t.cancel()


def guarded(action: str, during_demo: bool = False):
    async def check() -> None:
        if demo.running() and not during_demo:
            raise HTTPException(409, "the demo is playing, try again when it ends")
        limit(action)

    return [Depends(check)]


@app.post("/api/run", dependencies=guarded("run"))
async def run(body: RunIn):
    count = max(1, min(20, body.limit))

    async def go():
        for name in dict.fromkeys(body.sources):
            if name not in SOURCES:
                continue
            bus.publish("source", source=name, state="fetching")
            try:
                posts = await SOURCES[name](count)
                bus.publish("source", source=name, state="ok", count=len(posts))
            except Exception as e:
                posts = demo.samples(name)
                bus.publish("source", source=name, state="offline", count=len(posts), error=type(e).__name__)
            await demo.ingest(posts)

    task = asyncio.create_task(go())
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"ok": True}


@app.post("/api/fixtures", dependencies=guarded("fixtures"))
async def fixtures():
    await demo.ingest([RawPost(**f["post"]) for f in evals.load()])
    return {"ok": True}


@app.post("/api/samples", dependencies=guarded("samples"))
async def samples():
    await demo.ingest(demo.samples())
    return {"ok": True}


@app.post("/api/demo", dependencies=guarded("demo"))
async def play_demo():
    _cancel_fetches()
    demo.play()
    return {"ok": True}


@app.post("/api/settings", dependencies=guarded("settings"))
async def set_settings(body: SettingsIn):
    if body.extractor is not None:
        if body.extractor not in await evals.modes():
            raise HTTPException(400, f"extractor {body.extractor} is not available here")
        settings.extractor = body.extractor
    if body.chaos is not None:
        settings.chaos = max(0.0, min(0.6, body.chaos))
    if body.pace is not None:
        settings.pace = max(0.0, min(1.5, body.pace))
    if body.workers is not None:
        pool.start(body.workers)
    bus.publish("settings")
    return await state()


@app.post("/api/redrive", dependencies=guarded("redrive"))
async def redrive():
    db.q("UPDATE tasks SET status='queued', attempts=0, error=NULL, next_run_at=0 WHERE status='dead'")
    bus.publish("redrive")
    return {"ok": True}


@app.post("/api/kill/{worker}", dependencies=guarded("kill", during_demo=True))
async def kill(worker: str):
    return {"ok": pool.kill(worker)}


@app.post("/api/reset", dependencies=guarded("reset"))
async def reset():
    _cancel_fetches()
    demo.wipe()
    return {"ok": True}


def _clusters() -> list[dict]:
    global _cluster_cache
    version = db.version()
    if _cluster_cache[0] == version:
        return _cluster_cache[1]
    rows = {r["post_id"]: r for r in db.results() if r["job"]}
    items = [(pid, r["source"], Job.model_validate_json(r["job"])) for pid, r in rows.items()]
    groups, pairs = resolve.cluster(items)
    by_id = {i[0]: i for i in items}
    out = []
    for g in groups:
        rec, prov = resolve.golden([by_id[p] for p in g])
        out.append({"members": [{"id": p, "source": by_id[p][1], "title": by_id[p][2].title, "url": rows[p]["url"]} for p in g],
                    "record": rec.model_dump(exclude={"evidence"}), "provenance": prov,
                    "pairs": [p for p in pairs if p["a"] in g or p["b"] in g]})
    _cluster_cache = (version, out)
    return out


@app.get("/api/state")
async def state():
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM tasks GROUP BY status")}
    usage = [json.loads(r["usage"]) for r in db.q("SELECT usage FROM results WHERE job IS NOT NULL")]
    timings = [json.loads(r["timings"]) for r in db.q("SELECT timings FROM results")]
    avg = {}
    for s in ["clean", "extract", "validate", "resolve", "store"]:
        seen = [t[s] for t in timings if s in t]
        avg[s] = round(sum(seen) / len(seen)) if seen else None
    clusters = _clusters()
    return {
        "counts": counts, "stats": stats, "demo": demo.running(), "public": evals.PUBLIC,
        "holding": pool.holding, "settings": {"extractor": settings.extractor, "chaos": settings.chaos, "pace": settings.pace, "workers": pool.size},
        "workers": {n: ("up" if not t.done() else "down") for n, t in sorted(pool.tasks.items())},
        "modes": await evals.modes(), "usd": round(sum(u.get("usd", 0) for u in usage), 5),
        "tokens": sum(u.get("in", 0) + u.get("out", 0) for u in usage), "avg_ms": avg,
        "exact_dups": db.q("SELECT COUNT(*) n FROM results WHERE dup_of IS NOT NULL")[0]["n"],
        "clusters": clusters, "dead": [dict(r) for r in db.q("SELECT post_id, error, attempts FROM tasks WHERE status='dead'")],
    }


@app.get("/api/post/{post_id}")
async def post(post_id: str):
    p = db.q("SELECT * FROM posts WHERE id=?", (post_id,))
    if not p:
        raise HTTPException(404)
    t = db.q("SELECT * FROM tasks WHERE post_id=?", (post_id,))
    r = db.q("SELECT * FROM results WHERE post_id=?", (post_id,))
    res = dict(r[0]) if r else {}
    for k in ("job", "checks", "usage", "timings"):
        if res.get(k):
            res[k] = json.loads(res[k])
    return {"post": dict(p[0]), "task": dict(t[0]) if t else None, "result": res}


@app.get("/api/eval")
async def run_eval(mode: str = "rules"):
    if mode not in await evals.modes():
        raise HTTPException(400, f"{mode} is not available here")
    async with _eval_lock:
        if mode not in _eval_cache:
            _eval_cache[mode] = await evals.run(mode)
    return _eval_cache[mode]


@app.get("/api/stream")
async def stream():
    if bus.full():
        raise HTTPException(503, "too many live viewers right now")
    return StreamingResponse(bus.stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/")
async def index():
    return FileResponse(os.path.join(WEB, "index.html"))


app.mount("/", StaticFiles(directory=WEB), name="web")
