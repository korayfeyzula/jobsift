import hashlib
import json
import os
import re
import time

import httpx

from .models import RawPost

CACHE = os.environ.get("JOBSIFT_CACHE", os.path.join(os.path.dirname(__file__), "..", "data", "cache"))
UA = {"User-Agent": "jobsift-demo (portfolio project; one request per source per hour)"}
GREENHOUSE = ["gitlab", "vercel", "grafanalabs", "remote", "elastic", "cloudflare"]
LEVER = ["spotify", "palantir"]
ENG = re.compile(r"engineer|developer|\bswe\b|full[- ]?stack|backend|frontend", re.I)


async def _get(url: str) -> object:
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 3600:
        with open(path) as f:
            return json.load(f)
    async with httpx.AsyncClient(timeout=20, headers=UA, follow_redirects=True) as c:
        r = await c.get(url)
        r.raise_for_status()
    data = r.json()
    with open(path + ".tmp", "w") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)
    return data


async def greenhouse(limit: int) -> list[RawPost]:
    out = []
    per = max(1, limit // len(GREENHOUSE))
    for board in GREENHOUSE:
        data = await _get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
        jobs = [j for j in data.get("jobs", []) if ENG.search(j["title"]) and "remote" in json.dumps(j.get("location", {})).lower()]
        for j in jobs[:per]:
            out.append(RawPost(id=f"gh-{board}-{j['id']}", source="greenhouse", url=j.get("absolute_url", ""),
                               company_hint=j.get("company_name") or board, title_hint=j["title"],
                               text=f"{j['title']}\nLocation: {j.get('location', {}).get('name', '')}\n\n{j.get('content', '')}"))
    return out


async def lever(limit: int) -> list[RawPost]:
    out = []
    per = max(1, limit // len(LEVER))
    for co in LEVER:
        data = await _get(f"https://api.lever.co/v0/postings/{co}?mode=json")
        jobs = [j for j in data if ENG.search(j["text"])]
        for j in jobs[:per]:
            loc = j.get("categories", {}).get("location", "")
            body = j.get("descriptionPlain", "") + "\n" + "\n".join(
                f"{l['text']}\n{l.get('content', '')}" for l in j.get("lists", []))
            out.append(RawPost(id=f"lv-{co}-{j['id']}", source="lever", url=j.get("hostedUrl", ""), company_hint=co,
                               title_hint=j["text"], text=f"{j['text']}\nLocation: {loc} {j.get('workplaceType', '')}\n\n{body}"))
    return out


def _fix_encoding(s: str) -> str:
    """Remote OK often sends UTF-8 that was decoded as Latin-1."""
    try:
        return s.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return s


async def remoteok(limit: int) -> list[RawPost]:
    data = await _get("https://remoteok.com/api")
    jobs = [j for j in data[1:] if ENG.search(j.get("position", ""))][:limit]
    out = []
    for j in jobs:
        j = {k: _fix_encoding(v) if isinstance(v, str) else v for k, v in j.items()}
        sal = f"\nSalary: ${j['salary_min']:,} - ${j['salary_max']:,} per year" if j.get("salary_min") else ""
        out.append(RawPost(id=f"rok-{j['id']}", source="remoteok", url=j.get("url", ""), company_hint=j.get("company", ""),
                           title_hint=j.get("position", ""),
                           text=f"{j.get('position')}\nLocation: {j.get('location') or 'Remote'}{sal}\nTags: {', '.join(j.get('tags', []))}\n\n{j.get('description', '')}"))
    return out


async def hn(limit: int) -> list[RawPost]:
    hits = (await _get("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=5"))["hits"]
    story = next(h for h in hits if "who is hiring" in h["title"].lower())
    item = await _get(f"https://hn.algolia.com/api/v1/items/{story['objectID']}")
    out = []
    for c in item.get("children", []):
        text = c.get("text") or ""
        if "|" not in text[:300] or not re.search(r"remote", text[:400], re.I) or text.upper().startswith("SEEKING"):
            continue
        out.append(RawPost(id=f"hn-{c['id']}", source="hn", url=f"https://news.ycombinator.com/item?id={c['id']}", text=text))
        if len(out) >= limit:
            break
    return out


SOURCES = {"greenhouse": greenhouse, "lever": lever, "remoteok": remoteok, "hn": hn}
