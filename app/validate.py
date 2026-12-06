import re

from .models import Job, RawPost

RATES = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27, "CAD": 0.73, "AUD": 0.66}
PER_YEAR = {"year": 1, "month": 12, "hour": 1800}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def annual_usd(job: Job) -> tuple[int | None, int | None]:
    if job.salary_min is None or job.currency not in RATES or job.period is None:
        return None, None
    f = RATES[job.currency] * PER_YEAR[job.period]
    return int(job.salary_min * f), int((job.salary_max or job.salary_min) * f)


def check(job: Job, post: RawPost) -> list[dict]:
    """Return a list of checks. Failed checks null the field instead of keeping a guess."""
    out = []
    text = _norm(post.text)
    for field, quote in list(job.evidence.items()):
        ok = _norm(quote) in text
        out.append({"check": f"evidence for {field} is in the post", "ok": ok, "detail": quote[:80]})
        if not ok:
            job.evidence.pop(field)
            if field == "salary":
                job.salary_min = job.salary_max = job.currency = job.period = None
    if job.salary_min is not None and (job.currency is None or job.period is None):
        out.append({"check": "salary has a currency and a period", "ok": False, "detail": f"{job.salary_min} {job.currency} {job.period}"})
        job.salary_min = job.salary_max = job.currency = job.period = None
    if job.salary_min is not None:
        if job.salary_max is not None and job.salary_min > job.salary_max:
            job.salary_min, job.salary_max = job.salary_max, job.salary_min
            out.append({"check": "salary min <= max", "ok": False, "detail": "swapped"})
        lo, hi = annual_usd(job)
        plausible = lo is None or 5_000 <= lo <= 1_000_000 and hi <= 1_500_000
        out.append({"check": "salary is a plausible yearly amount", "ok": plausible, "detail": f"{lo}-{hi} USD/yr"})
        if not plausible:
            job.salary_min = job.salary_max = job.currency = job.period = None
    if job.currency is not None and job.currency not in RATES:
        out.append({"check": "known currency", "ok": False, "detail": job.currency})
    out.append({"check": "has title and company", "ok": bool(job.title and job.company), "detail": ""})
    return out
