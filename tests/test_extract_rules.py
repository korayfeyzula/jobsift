import pytest

from app.extract_rules import extract, salary
from app.models import RawPost


@pytest.mark.parametrize("text,want", [
    ("$120k - $150k a year", (120000, 150000, "USD", "year")),
    ("€4,000 – €5,500 per month", (4000, 5500, "EUR", "month")),
    ("70.000 – 85.000 € brutto/Jahr", (70000, 85000, "EUR", "year")),
    ("USD 60-80/hour", (60, 80, "USD", "hour")),
    ("up to £95,000", (95000, 95000, "GBP", "year")),
    ("$130,000 to $160,000", (130000, 160000, "USD", "year")),
])
def test_salary_formats(text, want):
    s = salary(text)
    assert (s["salary_min"], s["salary_max"], s["currency"], s["period"]) == want


@pytest.mark.parametrize("text", ["Go to our site", "competitive salary", "3 days in office", "Series B, 40 people", "We raised $781M in funding", "between 10-20 people", "valued at $22B"])
def test_no_salary_invented(text):
    assert salary(text) == {}


def test_go_language_vs_go_to():
    lang = extract(RawPost(id="a", source="hn", text="Acme | Backend | Remote\nWe write Go and Python."))
    verb = extract(RawPost(id="b", source="hn", text="Acme | Backend | Remote\nGo to acme.example. Go-to person for APIs."))
    assert "go" in lang.stack and "go" not in verb.stack


def test_hn_header_gives_company_and_title():
    j = extract(RawPost(id="c", source="hn", text="Fable AI | Senior ML Engineer | Remote (Worldwide)\nPyTorch"))
    assert (j.company, j.title, j.seniority, j.remote) == ("Fable AI", "Senior ML Engineer", "senior", "remote")
