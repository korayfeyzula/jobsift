import os

import anthropic

from .models import REGIONS, STACK, Job, RawPost

MODEL = os.environ.get("JOBSIFT_MODEL", "claude-haiku-5-5")
PRICE_IN, PRICE_OUT = 0.10, 0.50

SYSTEM = (
    "You extract structured fields from one job post. Use only what the post says. "
    "If a field is not stated, leave it null, empty or 'unknown'; never guess a salary. "
    "Salary: the numbers as written, in the stated currency (ISO code) and period. "
    "Regions: where a remote candidate may live, not where the office is. "
    f"Stack: only items from this list: {', '.join(STACK)}. "
    f"Regions: only items from this list: {', '.join(REGIONS)}. "
    "Evidence: for each field you filled, copy the exact short phrase from the post that supports it."
)

TOOL = {
    "name": "save_job",
    "description": "Save the fields extracted from the job post.",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "company": {"type": "string"},
            "seniority": {"enum": ["junior", "mid", "senior", "staff", "lead", "unknown"]},
            "remote": {"enum": ["remote", "hybrid", "onsite", "unknown"]},
            "regions": {"type": "array", "items": {"enum": REGIONS}},
            "salary_min": {"type": ["integer", "null"]},
            "salary_max": {"type": ["integer", "null"]},
            "currency": {"type": ["string", "null"]},
            "period": {"enum": ["year", "month", "hour", None]},
            "stack": {"type": "array", "items": {"enum": STACK}},
            "evidence": {
                "type": "object",
                "description": "field name -> exact quote from the post; quote the pay text under the key 'salary'",
                "additionalProperties": {"type": "string"},
            },
        },
        "required": ["title", "company", "seniority", "remote", "regions", "stack", "evidence"],
    },
}


class ExtractError(Exception):
    pass


def available() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


_client: anthropic.AsyncAnthropic | None = None


def client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(timeout=30, max_retries=0)
    return _client


async def extract(post: RawPost) -> tuple[Job, dict]:
    hints = f"Source: {post.source}. Company hint: {post.company_hint or '-'}. Title hint: {post.title_hint or '-'}."
    try:
        msg = await client().messages.create(
            model=MODEL,
            max_tokens=1024,
            system=SYSTEM,
            tools=[TOOL],
            tool_choice={"type": "tool", "name": "save_job"},
            messages=[{"role": "user", "content": f"{hints}\n\n<post>\n{post.text}\n</post>"}],
        )
    except (anthropic.APITimeoutError, anthropic.APIConnectionError, anthropic.RateLimitError,
            anthropic.InternalServerError) as e:
        raise ExtractError(type(e).__name__) from e
    if msg.stop_reason == "max_tokens":
        raise ExtractError("max_tokens")
    block = next((b for b in msg.content if b.type == "tool_use"), None)
    if block is None:
        raise ExtractError(f"no tool call (stop_reason={msg.stop_reason})")
    usage = {"in": msg.usage.input_tokens, "out": msg.usage.output_tokens}
    usage["usd"] = round((usage["in"] * PRICE_IN + usage["out"] * PRICE_OUT) / 1e6, 6)
    data = {k: v for k, v in dict(block.input).items() if v is not None}
    try:
        return Job.model_validate(data), usage
    except ValueError as e:
        raise ExtractError(f"schema: {e}") from e
