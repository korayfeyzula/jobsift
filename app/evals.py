import itertools
import json
import os
import time

from . import extract_llm, extract_local, extract_rules, resolve, validate
from .clean import to_text
from .models import Job, RawPost

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "data", "fixtures.json")
EXACT = ["seniority", "remote", "salary_min", "salary_max", "currency", "period"]


def load() -> list[dict]:
    with open(FIXTURES) as f:
        return json.load(f)


def field_scores(job: Job, exp: dict) -> dict[str, float]:
    s = {f: float(getattr(job, f) == exp.get(f)) for f in EXACT}
    s["title"] = float(resolve.title_tokens(job.title) == resolve.title_tokens(exp["title"]))
    s["company"] = float(resolve.norm_company(job.company) == resolve.norm_company(exp["company"]))
    s["regions"] = float(set(job.regions) == set(exp["regions"]))
    got, want = set(job.stack), set(exp["stack"])
    p = len(got & want) / len(got) if got else float(not want)
    r = len(got & want) / len(want) if want else 1.0
    s["stack"] = 2 * p * r / (p + r) if p + r else 0.0
    return s


def merge_scores(fx: list[dict], jobs: dict[str, Job]) -> dict:
    items = [(f["post"]["id"], f["post"]["source"], jobs[f["post"]["id"]]) for f in fx if f["post"]["id"] in jobs]
    clusters, _ = resolve.cluster(items)
    pred = {frozenset(p) for c in clusters for p in itertools.combinations(sorted(c), 2)}
    gold_of = {f["post"]["id"]: f["cluster"] for f in fx}
    gold = {frozenset((a, b)) for a, b in itertools.combinations(sorted(gold_of), 2) if gold_of[a] == gold_of[b]}
    tp = len(pred & gold)
    return {"precision": tp / len(pred) if pred else 1.0, "recall": tp / len(gold) if gold else 1.0,
            "wrong_merges": [sorted(p) for p in pred - gold], "missed": [sorted(p) for p in gold - pred]}


async def run(mode: str) -> dict:
    fx = load()
    jobs, per_post, usd, ms = {}, [], 0.0, 0
    for f in fx:
        post = RawPost(**f["post"])
        post.text = to_text(post.text)
        t = time.perf_counter()
        try:
            if mode == "claude":
                job, u = await extract_llm.extract(post)
            elif mode == "local":
                job, u = await extract_local.extract(post)
            else:
                job, u = extract_rules.extract(post), {"usd": 0.0}
        except extract_llm.ExtractError as e:
            per_post.append({"id": post.id, "error": str(e)})
            continue
        ms += round((time.perf_counter() - t) * 1000)
        validate.check(job, post)
        jobs[post.id] = job
        usd += u.get("usd", 0.0)
        sc = field_scores(job, f["expect"])
        per_post.append({"id": post.id, "scores": sc, "got": job.model_dump(exclude={"evidence"}),
                         "want": f["expect"]})
    scored = [p for p in per_post if "scores" in p]
    fields = {k: round(sum(p["scores"][k] for p in scored) / max(1, len(fx)), 3) for k in (scored[0]["scores"] if scored else [])}
    return {"mode": mode, "posts": len(fx), "errors": len(fx) - len(scored), "fields": fields,
            "overall": round(sum(fields.values()) / max(1, len(fields)), 3), "merge": merge_scores(fx, jobs),
            "usd_per_post": round(usd / max(1, len(scored)), 6), "ms_per_post": round(ms / max(1, len(scored))),
            "posts_detail": per_post}


PUBLIC = os.environ.get("JOBSIFT_PUBLIC") == "1"
_local: tuple[float, bool] = (0.0, False)


async def modes() -> list[str]:
    """Public hosting offers only the rules extractor, so visitors cannot spend API credit or load a model."""
    global _local
    if PUBLIC:
        return ["rules"]
    if time.monotonic() - _local[0] > 30:
        _local = (time.monotonic(), await extract_local.available())
    out = ["rules"]
    if _local[1]:
        out.append("local")
    if extract_llm.available():
        out.append("claude")
    return out
