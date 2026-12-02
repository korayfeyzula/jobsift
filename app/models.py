from typing import Literal

from pydantic import BaseModel, Field

Seniority = Literal["junior", "mid", "senior", "staff", "lead", "unknown"]
Remote = Literal["remote", "hybrid", "onsite", "unknown"]
Period = Literal["year", "month", "hour"]


class RawPost(BaseModel):
    id: str
    source: str
    url: str = ""
    company_hint: str = ""
    title_hint: str = ""
    text: str


class Job(BaseModel):
    title: str = ""
    company: str = ""
    seniority: Seniority = "unknown"
    remote: Remote = "unknown"
    regions: list[str] = Field(default_factory=list)
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    period: Period | None = None
    stack: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)


FIELDS = ["title", "company", "seniority", "remote", "regions", "salary_min", "salary_max", "currency", "period", "stack"]

STACK = [
    "python", "typescript", "javascript", "go", "rust", "java", "kotlin", "c#", ".net", "c++", "ruby", "php", "scala", "elixir",
    "react", "next.js", "vue", "angular", "svelte", "node.js", "django", "fastapi", "flask", "rails", "spring",
    "postgresql", "mysql", "mongodb", "redis", "kafka", "rabbitmq", "elasticsearch",
    "aws", "gcp", "azure", "kubernetes", "docker", "terraform", "graphql",
    "llm", "rag", "pytorch", "langchain", "langgraph",
]

REGIONS = ["worldwide", "us", "canada", "latam", "europe", "eu", "uk", "emea", "apac", "germany"]
