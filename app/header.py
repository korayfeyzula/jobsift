"""Pick company and title out of a free-form "Who is hiring" header like `Acme (YC S22) | Berlin | Senior SRE | ONSITE`."""
import re

ROLE = re.compile(
    r"\b(engineers?|engineering|eng(?:'?s)?|developers?|devs?|designers?|scientists?|managers?|architects?|analysts?|"
    r"researchers?|specialists?|consultants?|administrators?|sysadmins?|programmers?|coders?|technicians?|officers?|"
    r"recruiters?|marketers?|writers?|testers?|executives?|associates?|directors?|closers?|setters?|accountants?|"
    r"interns?|leads?|head of|vp|vpe|cto|co-?founders?|founders?|sre|devops|fde|swe|sde|pm|"
    r"member of (?:the )?technical staff|sales rep|roles?|positions?|hackers|evangelists)\b", re.I)
STRONG = re.compile(r"\b(engineers?|developers?|scientists?|designers?|managers?|architects?|sre|swe)\b", re.I)
EMPLOYMENT = re.compile(r"^(full|part)[- ]?time\b|^contract\b|^interns?(hips?)?\b|^visa\b", re.I)
PLACE = re.compile(r"^(remote|hybrid|on-?site|in[- ](office|person)|fully remote)\b", re.I)
URL = re.compile(r"https?://\S+|\bwww\.\S+|\b[\w-]+\.(com|io|ai|co|dev|so|org|net|de|uk|example)(/\S*)?\b", re.I)
NOTE = re.compile(r"\s*\((?:yc\b|y combinator|series\b|seed\b|pre-seed|https?:|www\.|[\w-]+\.(?:com|io|ai))[^)]*\)|\s+yc\s?['’]?\s?[swfp]?\d{2}\b", re.I)
HIRING = re.compile(r"^(.{2,60}?)\s+is\s+hiring\s*(?::|an?\b)?\s*(.*)$", re.I)
MAX_TITLE = 110


def _tidy(s: str) -> str:
    s = s.strip().strip("*_").strip()
    if len(s) > 1 and s[0] == "[" and s[-1] == "]":
        s = s[1:-1].strip()
    return s.strip(" -–—:,;")


def _shorten(s: str) -> str:
    if len(s) > MAX_TITLE:
        s = re.split(r"(?<=[a-z)]{3})\.\s+(?=[A-Z])", s)[0]
    if len(s) <= MAX_TITLE:
        return _tidy(s)
    return _tidy(s[:MAX_TITLE].rsplit(" ", 1)[0]) + "…"


def _company(s: str) -> str:
    s = URL.sub("", NOTE.sub("", s))
    s = _tidy(re.sub(r"\(\s*\)", "", s))
    return s if len(s) <= 70 else ""


def _is_title(s: str) -> bool:
    if not ROLE.search(s) or PLACE.match(s) or re.search(r"\broles available\b", s, re.I):
        return False
    if EMPLOYMENT.match(s) and not STRONG.search(s):
        return False
    return bool(ROLE.search(URL.sub("", s)))


def parse(text: str) -> tuple[str, str]:
    """Return (company, title). Either is empty when the header does not say."""
    lines = text.split("\n")
    first = _tidy(lines[0])
    parts = [p for p in (_tidy(x) for x in first.split("|")) if p]
    if len(parts) < 2:
        parts = [p for p in (_tidy(x) for x in re.split(r"\s+[–—-]\s+", first)) if p]
    if not parts:
        return "", ""
    company, title, rest = parts[0], "", parts[1:]
    hiring = HIRING.match(company)
    if hiring:
        company = hiring[1]
        rest = [hiring[2], *rest] if hiring[2] else rest
    elif len(parts) == 1:
        return "", _shorten(first) if _is_title(first) and len(first) <= MAX_TITLE else ""
    elif STRONG.search(company) and not STRONG.search(rest[0]) and not PLACE.match(rest[0]):
        title, company, rest = company, "" if re.match(r"(we.re |now )?hiring", rest[0], re.I) else rest[0], rest[1:]
    title = title or next((p for p in rest if _is_title(p)), "")
    if not title:
        bullets = (re.match(r"\s*(?:[-*•·]|\d[.)])\s+(.{3,80})$", line) for line in lines[1:40])
        title = next((m[1] for m in bullets if m and "|" not in m[1] and STRONG.search(m[1])), "")
    title = re.sub(r"^/\^|\$/i?$", "", title).replace("-?", "-")
    return _company(company), _shorten(URL.sub("", title)) if title else ""
