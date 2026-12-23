import re

from .models import FIELDS, Job

SUFFIX = r"(inc|ltd|llc|gmbh|ag|sa|bv|plc|corp|co|limited|oy|ab|sas|srl)"
SOURCE_RANK = {"greenhouse": 0, "lever": 0, "remoteok": 1, "hn": 2, "fixture": 1}
TITLE_SWAPS = [(r"\bsr\b\.?", "senior"), (r"\bjr\b\.?", "junior"), (r"full[- ]?stack", "fullstack"),
               (r"back[- ]?end", "backend"), (r"front[- ]?end", "frontend"), (r"\beng\b", "engineer"),
               (r"\bswe\b", "software engineer"), (r"\bdev\b|\bdeveloper\b", "engineer"), (r"\bml\b", "machine learning")]
NOISE = {"remote", "hybrid", "the", "a", "an", "and", "or", "of", "for", "in", "at", "with", "m", "f", "d", "w", "x",
         "us", "eu", "emea", "europe", "worldwide", "anywhere", "contract", "full", "time", "fulltime"}
LEVELS = {"junior", "mid", "senior", "staff", "principal", "lead", "head", "intern"}


def norm_company(name: str) -> str:
    s = re.sub(r"\(.*?\)", " ", name.lower())
    s = re.sub(r"[^\w]+|_", " ", s.replace(".", "")).strip()
    while True:
        cut = re.sub(rf"\s+{SUFFIX}$", "", s)
        if cut == s:
            return re.sub(r"\s+", " ", s)
        s = cut


def title_tokens(title: str) -> set[str]:
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", title.lower().split("|")[0])
    for rx, rep in TITLE_SWAPS:
        s = re.sub(rx, rep, s)
    return {t for w in re.findall(r"[a-z0-9+#.]+", s) if (t := w.rstrip(".")) and t not in NOISE}


def _level(tokens: set[str]) -> str:
    return next((t for t in sorted(tokens) if t in LEVELS), "")


def score(a: Job, b: Job) -> dict:
    """Similarity of two posts from the same company. Different seniority is a hard no."""
    ta, tb = title_tokens(a.title), title_tokens(b.title)
    if _level(ta) != _level(tb):
        return {"score": 0.0, "why": f"seniority differs ({_level(ta) or 'none'} vs {_level(tb) or 'none'})"}
    jac = len(ta & tb) / max(1, len(ta | tb))
    region = 1.0 if not a.regions or not b.regions or set(a.regions) & set(b.regions) else 0.0
    sal = 1.0
    if a.salary_min and b.salary_min and a.currency == b.currency and a.period == b.period:
        lo, hi = max(a.salary_min, b.salary_min), min(a.salary_max or a.salary_min, b.salary_max or b.salary_min)
        sal = 1.0 if lo <= hi * 1.1 else 0.0
    s = round(0.7 * jac + 0.15 * region + 0.15 * sal, 3)
    if ta != tb:
        return {"score": round(0.7 * jac, 3), "why": f"titles differ in {', '.join(sorted(ta ^ tb))}"}
    return {"score": s, "why": f"title overlap {jac:.2f}, region {'match' if region else 'differs'}, salary {'fits' if sal else 'differs'}"}


THRESHOLD = 0.75


def cluster(items: list[tuple[str, str, Job]]) -> tuple[list[list[str]], list[dict]]:
    """items: (post_id, source, job). Block by company, compare pairs, union-find. Returns clusters + pair log."""
    parent = {pid: pid for pid, _, _ in items}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    blocks: dict[str, list[tuple[str, str, Job]]] = {}
    for it in items:
        key = norm_company(it[2].company)
        if key:
            blocks.setdefault(key, []).append(it)
    pairs = []
    for key, group in blocks.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                (pa, _, ja), (pb, _, jb) = group[i], group[j]
                s = score(ja, jb)
                merged = s["score"] >= THRESHOLD
                pairs.append({"a": pa, "b": pb, "company": key, **s, "merged": merged})
                if merged:
                    parent[find(pa)] = find(pb)
    groups: dict[str, list[str]] = {}
    for pid in parent:
        groups.setdefault(find(pid), []).append(pid)
    return sorted(groups.values(), key=len, reverse=True), pairs


def golden(members: list[tuple[str, str, Job]]) -> tuple[Job, dict[str, str]]:
    """Pick each field from the most trusted source that has it. Return the record and where each field came from."""
    ranked = sorted(members, key=lambda m: SOURCE_RANK.get(m[1], 3))
    rec, prov = Job(), {}
    pay = ("salary_min", "salary_max", "currency", "period")
    paid = next(((pid, job) for pid, _, job in ranked if job.salary_min is not None), None)
    if paid:
        for f in pay:
            setattr(rec, f, getattr(paid[1], f))
            prov[f] = paid[0]
    for f in (f for f in FIELDS if f not in pay):
        for pid, _, job in ranked:
            v = getattr(job, f)
            if v not in (None, "", [], "unknown"):
                setattr(rec, f, v)
                prov[f] = pid
                break
    for f in ("stack", "regions"):
        merged = sorted({v for _, _, j in members for v in getattr(j, f)})
        if merged and len(members) > 1:
            setattr(rec, f, merged)
            prov[f] = "all"
    return rec, prov
