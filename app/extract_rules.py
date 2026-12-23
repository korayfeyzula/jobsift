import re

from . import header
from .models import Job, RawPost

NUM = r"(\d{1,3}(?:[.,\s]\d{3})+|\d+(?:\.\d+)?)\s*([kK])?"
CUR = r"(CA\$|AU\$|C\$|A\$|\$|€|£|USD|EUR|GBP|CAD|AUD)"
SALARY = re.compile(
    rf"{CUR}?\s?{NUM}\s?{CUR}?\s*(?:-|–|—|to)\s*{CUR}?\s?{NUM}\s?{CUR}?|{CUR}\s?{NUM}|{NUM}\s?{CUR}"
)
CODES = {"$": "USD", "€": "EUR", "£": "GBP", "USD": "USD", "EUR": "EUR", "GBP": "GBP", "CAD": "CAD", "AUD": "AUD",
         "CA$": "CAD", "C$": "CAD", "AU$": "AUD", "A$": "AUD"}
OTHER_CUR = r"(?:MXN|COP|ARS|CLP|BRL|SGD|HKD|NZD|INR)"
NOT_PAY = r"\b(bonus|stipend|budget|allowance|prize|funding|raised|round|seed|arr|revenue|valuation|credits?)\b"
PERIODS = [
    ("hour", r"/\s?h(?:(?:ou)?r)?\b|per hour|hourly|an hour"),
    ("month", r"/\s?mo(?:nth)?\b|per month|a month|monthly|pro monat|/monat"),
    ("year", r"/\s?y(?:ea)?r\b|per year|a year|annual|annually|p\.a\.|/jahr|pro jahr|per annum"),
]
REGION_PATTERNS = [
    ("worldwide", r"\b(?i:anywhere|worldwide|globally|global team|remote \(global\))\b"),
    ("us", r"\b(?:US|USA)\b(?!\$)|(?<!\w)U\.S\.|\b(?i:united states|us only|us-based|north america|americas)\b"),
    ("canada", r"\b(?i:canada|north america|americas)\b"),
    ("latam", r"\b(?i:latam|latin america|americas)\b"),
    ("europe", r"\b(?i:europe|european)\b"),
    ("eu", r"\b(?:EU|eu)\b"),
    ("uk", r"\b(?:UK|(?i:united kingdom))\b"),
    ("emea", r"\b(?i:emea)\b"),
    ("apac", r"\b(?i:apac)\b"),
    ("germany", r"\b(?i:germany|berlin|munich|hamburg)\b"),
]
STACK_ALIASES = {
    "python": r"\bpython\b", "typescript": r"\b(?i:typescript)\b|\bTS\b(?!/SCI)", "javascript": r"\bjavascript\b",
    "go": r"\bgolang\b|(?<![\w-])Go(?![\w-])(?!\s+(?i:to|live|ahead|further|beyond)\b)", "rust": r"\brust\b",
    "java": r"\bjava\b(?!script)", "kotlin": r"\bkotlin\b", "c#": r"(?<!\w)c#", ".net": r"(?<!\w)\.net\b|\bdotnet\b",
    "c++": r"(?<!\w)c\+\+", "ruby": r"\bruby\b", "php": r"\bphp\b", "scala": r"\bscala\b", "elixir": r"\belixir\b",
    "react": r"\breact(?:\.?js)?\b(?!\s+native)", "next.js": r"\bnext\.?js\b", "vue": r"\bvue(?:\.?js)?\b",
    "angular": r"\bangular\b", "svelte": r"\bsvelte(?:kit)?\b", "node.js": r"\bnode(?:\.?js)?\b",
    "django": r"\bdjango\b", "fastapi": r"\bfastapi\b", "flask": r"\bflask\b", "rails": r"\brails\b",
    "spring": r"\bspring\b(?!\s+(?:20\d\d|of\b))", "postgresql": r"\bpostgres(?:ql)?\b", "mysql": r"\bmysql\b",
    "mongodb": r"\bmongo(?:db)?\b", "redis": r"\bredis\b", "kafka": r"\bkafka\b", "rabbitmq": r"\brabbitmq\b",
    "elasticsearch": r"\belasticsearch\b", "aws": r"\baws\b", "gcp": r"\bgcp\b|google cloud", "azure": r"\bazure\b",
    "kubernetes": r"\bkubernetes\b|\bk8s\b", "docker": r"\bdocker\b", "terraform": r"\bterraform\b",
    "graphql": r"\bgraphql\b", "llm": r"\bllms?\b", "rag": r"\brag\b", "pytorch": r"\bpytorch\b",
    "langchain": r"\blangchain\b", "langgraph": r"\blanggraph\b",
}
CASE_SENSITIVE = {"go", "typescript"}


def _num(s: str, k: str | None) -> int:
    if re.fullmatch(r"\d{1,3}(?:[.,\s]\d{3})+", s):
        v = float(re.sub(r"[.,\s]", "", s))
    else:
        v = float(s)
    return int(v * 1000 if k else v)


def salary(text: str) -> dict:
    for m in SALARY.finditer(text):
        g = m.groups()
        if re.match(r"\s?(m|b|bn|million|billion)\b", text[m.end(): m.end() + 9], re.I):
            continue
        if g[1] is not None:
            marks = [c for c in (g[0], g[3], g[4], g[7]) if c]
            cur = next((c for c in marks if CODES[c] != "USD" and c[0] in "CA"), marks[0] if marks else None)
            if cur is None:
                continue
            lo, hi = _num(g[1], g[2] or g[6]), _num(g[5], g[6])
        elif g[9] is not None:
            cur, lo = g[8], _num(g[9], g[10])
            hi = lo
        else:
            cur, lo = g[13], _num(g[11], g[12])
            hi = lo
        if hi < 10:
            continue
        before, after = text[max(0, m.start() - 24): m.start()], text[m.end(): m.end() + 24]
        if cur == "$" and (re.search(rf"(?:\b(?:R|HK|S|NZ|MX)|US\s?R|\b{OTHER_CUR}\s?)$", before) or re.match(rf"\s*{OTHER_CUR}\b", after)):
            continue
        suffix = re.match(r"\s*(CAD|AUD)\b", after)
        if suffix and CODES[cur] == "USD":
            cur = suffix[1]
        if re.match(rf"\W*(?:[a-z-]+\s+){{0,2}}{NOT_PAY}", after, re.I) or re.search(rf"{NOT_PAY}\s+(?:of\s+)?$", before, re.I):
            continue
        window = text[m.end(): m.end() + 40].lower().split("\n")[0].split(";")[0]
        period = next((p for p, rx in PERIODS if re.search(rx, window)), None)
        if lo == hi and period is None and hi < 20000:
            continue
        if period is None:
            period = "hour" if hi < 500 else "month" if hi < 25000 else "year"
        return {"salary_min": min(lo, hi), "salary_max": max(lo, hi), "currency": CODES[cur], "period": period,
                "quote": m.group(0).strip()}
    return {}


def seniority(title: str) -> str:
    t = re.sub(r"member of (the )?technical staff", "", title.lower())
    for level, rx in [("staff", r"\b(staff|principal)\b"), ("lead", r"\blead\b|head of"), ("senior", r"senior|\bsr\b\.?"),
                      ("junior", r"junior|\bjr\b|graduate|\bintern(ship)?s?\b"), ("mid", r"\bmid\b|intermediate|\bii\b")]:
        if re.search(rx, t):
            return level
    return "unknown"


MODES = [("hybrid", r"\bhybrid\b"), ("remote", r"(?<!not )(?<!no )\b(?:fully |100% )?remote\b(?![- ]control)"),
         ("onsite", r"\bon[- ]?site\b|\bin[- ](?:office|person)\b")]


def focus(text: str) -> str:
    """The header line and any `Location:` line, where posts state place and remote policy."""
    lines = text.split("\n")
    return "\n".join([lines[0], *(x for x in lines[1:] if re.match(r"\s*(location|standort)\s*:", x, re.I))])


def remote(text: str) -> tuple[str, str]:
    for scope in (focus(text), text):
        for mode, rx in MODES:
            m = re.search(rx, scope, re.I)
            if m:
                return mode, m.group(0)
    return "unknown", ""


def regions(text: str) -> list[str]:
    near = "\n".join(x for x in re.split(r"[\n!?]|\.\s", text) if re.search(r"(?i)remote|hiring|based|time ?zone|only\b", x))
    for scope in (focus(text), near):
        found = [r for r, rx in REGION_PATTERNS if re.search(rx, scope)]
        if found:
            return found
    return []


def extract(post: RawPost) -> Job:
    text = post.text
    head_company, head_title = header.parse(text)
    company = post.company_hint or head_company
    title = post.title_hint or head_title
    job = Job(title=title, company=company, seniority=seniority(title))
    job.remote, q = remote(text)
    if q:
        job.evidence["remote"] = q
    job.regions = regions(text)
    low = text.lower()
    found = []
    for name, rx in STACK_ALIASES.items():
        m = re.search(rx, text if name in CASE_SENSITIVE else low)
        if m:
            found.append(name)
            job.evidence.setdefault("stack", text[m.start(): m.end()])
    job.stack = found
    s = salary(text)
    if s:
        job.evidence["salary"] = s.pop("quote")
        for k, v in s.items():
            setattr(job, k, v)
    return job
