import json
import os

import httpx

from .extract_llm import SYSTEM, ExtractError
from .models import REGIONS, STACK, Job, RawPost

URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
MODEL = os.environ.get("JOBSIFT_LOCAL_MODEL", "qwen4")


# Grammar-constrained decoding works best with flat, required fields and no nullable unions,
# so "not stated" is 0 / "none" here and mapped back to null below.
SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "company": {"type": "string"},
        "seniority": {"enum": ["junior", "mid", "senior", "staff", "lead", "unknown"]},
        "remote": {"enum": ["remote", "hybrid", "onsite", "unknown"]},
        "regions": {"type": "array", "items": {"enum": REGIONS}},
        "salary_quote": {"type": "string", "description": "exact salary text from the post, or empty"},
        "salary_min": {"type": "integer", "minimum": 0, "maximum": 2000000},
        "salary_max": {"type": "integer", "minimum": 0, "maximum": 2000000},
        "currency": {"enum": ["USD", "EUR", "GBP", "none"]},
        "period": {"enum": ["year", "month", "hour", "none"]},
        "remote_quote": {"type": "string"},
        "stack": {"type": "array", "items": {"enum": STACK}},
    },
    "required": ["title", "company", "seniority", "remote", "regions", "salary_quote", "salary_min", "salary_max",
                 "currency", "period", "remote_quote", "stack"],
}
HOW = ("Fill every field. salary_min and salary_max are the two numbers of the range written out in full "
       "(70k means 70000, 70.000 means 70000); if one number, use it for both; 0 if no salary. "
       "remote is 'remote' if the post says the job is remote, 'hybrid' or 'onsite' if it says so.")


def _to_job(d: dict) -> Job:
    ev = {k: d[q] for k, q in (("salary", "salary_quote"), ("remote", "remote_quote")) if d.get(q)}
    no_pay = not d.get("salary_min") or d.get("currency") == "none" or d.get("period") == "none"
    return Job(title=d["title"], company=d["company"], seniority=d["seniority"], remote=d["remote"], regions=d["regions"],
               stack=d["stack"], evidence=ev, salary_min=None if no_pay else d["salary_min"],
               salary_max=None if no_pay else d["salary_max"] or d["salary_min"],
               currency=None if no_pay else d["currency"], period=None if no_pay else d["period"])


async def available() -> bool:
    try:
        async with httpx.AsyncClient(timeout=2) as c:
            r = await c.get(f"{URL}/api/tags")
        return any(m["name"].split(":")[0] == MODEL for m in r.json().get("models", []))
    except (httpx.HTTPError, ValueError):
        return False


async def extract(post: RawPost) -> tuple[Job, dict]:
    body = {
        "model": MODEL,
        "stream": False,
        "think": False,
        "format": SCHEMA,
        "options": {"temperature": 0},
        "messages": [
            {"role": "system", "content": SYSTEM + " " + HOW},
            {"role": "user", "content": f"Company hint: {post.company_hint or '-'}. Title hint: {post.title_hint or '-'}.\n\n<post>\n{post.text}\n</post>"},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            r = await c.post(f"{URL}/api/chat", json=body)
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise ExtractError(type(e).__name__) from e
    out = r.json()
    try:
        job = _to_job(json.loads(out["message"]["content"]))
    except (ValueError, KeyError) as e:
        raise ExtractError(f"schema: {str(e)[:120]}") from e
    return job, {"in": out.get("prompt_eval_count", 0), "out": out.get("eval_count", 0), "usd": 0.0}
