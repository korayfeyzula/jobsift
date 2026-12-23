import hashlib
import html
import re

TAG = re.compile(r"</?[a-zA-Z!][^>]*>")
BLOCK = re.compile(r"</?(p|div|li|ul|ol|br|h[1-6]|tr)[^>]*>", re.I)
SPACES = re.compile(r"[ \t\u00a0]+")
LINES = re.compile(r"\n\s*\n+")


def to_text(raw: str) -> str:
    s = html.unescape(html.unescape(raw or ""))
    s = BLOCK.sub("\n", s)
    s = TAG.sub("", s)
    s = SPACES.sub(" ", s)
    s = LINES.sub("\n\n", s)
    return "\n".join(line.strip() for line in s.splitlines()).strip()[:12000]


def content_hash(text: str) -> str:
    norm = re.sub(r"[^\w+#]+", " ", text.lower()).strip()
    return hashlib.sha256(norm.encode()).hexdigest()[:16]
