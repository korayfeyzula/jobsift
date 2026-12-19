import pytest

from app.extract_rules import extract, regions, remote, salary
from app.header import parse
from app.models import RawPost
from app.resolve import norm_company


@pytest.mark.parametrize("header,company,title", [
    ("Acme | Senior Backend Engineer | Remote", "Acme", "Senior Backend Engineer"),
    ("Acme (Series B) | ONSITE | San Francisco, CA", "Acme", ""),
    ("Acme (YC S22) | Berlin | ONSITE | Founding Engineer | €100k", "Acme", "Founding Engineer"),
    ("Acme | Canada | Full Time | Engineer | Remote(Canada)", "Acme", "Engineer"),
    ("Acme | https://acme.example | Data Engineer + Database Administrator", "Acme", "Data Engineer + Database Administrator"),
    ("Acme (https://www.acme.example) | AI Product Engineer | REMOTE", "Acme", "AI Product Engineer"),
    ("Acme YC'25| AI Engineer | REMOTE", "Acme", "AI Engineer"),
    ("Acme|http://acme.example/| Video | Remote | Full Time", "Acme", ""),
    ("Full Stack Engineer | Ajax | NYC Onsite | $210K", "Ajax", "Full Stack Engineer"),
    ("Software Engineer, Platform | We're Hiring (100% US Remote)", "", "Software Engineer, Platform"),
    ("*Acme Is Hiring: AI Engineers & Designers | Remote (US)*", "Acme", "AI Engineers & Designers"),
    ("Acme | Stockholm | Full time, interns/co-ops | Hybrid", "Acme", ""),
    ("Acme | Software Engineering Intern (OCaml) | London", "Acme", "Software Engineering Intern (OCaml)"),
    ("Acme | REMOTE | HYBRID, ONSITE and REMOTE roles available - USA only", "Acme", ""),
    ("Acme | /^Full-?stack Engineer$/i | Remote", "Acme", "Full-stack Engineer"),
    ("Acme | [Security Engineer] | REMOTE", "Acme", "Security Engineer"),
    ("Acme - Senior Data Engineer - Remote", "Acme", "Senior Data Engineer"),
    ("We are building something new, come talk to us.", "", ""),
])
def test_header_shapes(header, company, title):
    assert parse(header) == (company, title)


def test_title_from_bullets_when_header_has_none():
    assert parse("Acme | Berlin | ONSITE\nOpen roles:\n- Senior SRE\n- Office dog") == ("Acme", "Senior SRE")


def test_very_long_header_is_cut():
    assert len(parse("Acme | " + "Engineer, " * 60 + "| Remote")[1]) <= 111


@pytest.mark.parametrize("text", [
    "€10k Signing Bonus", "$500 learning budget", "We raised $12M", "$5M-$10M ARR", "$2,000 home office stipend",
    "R$ 30,000 contest prize", "₹12–18 LPA", "¥10M to ¥14M per year", "a $1,000 referral",
])
def test_money_that_is_not_pay(text):
    assert salary(text) == {}


@pytest.mark.parametrize("text,want", [
    ("CA$130K-CA$240K + equity", (130000, 240000, "CAD", "year")),
    ("$100K–$120K CAD base", (100000, 120000, "CAD", "year")),
    ("$38-54/h", (38, 54, "USD", "hour")),
    ("£2,500-£3,000/month", (2500, 3000, "GBP", "month")),
    ("90k € to 105k €", (90000, 105000, "EUR", "year")),
])
def test_more_salary_shapes(text, want):
    s = salary(text)
    assert (s["salary_min"], s["salary_max"], s["currency"], s["period"]) == want


def test_join_us_is_not_a_region():
    assert regions("Acme | Engineer | Remote (EU)\nCome join us and help us grow.") == ["eu"]


def test_header_wins_over_body_for_remote():
    assert remote("Acme | Engineer | ONSITE (not remote)\nWe build hybrid search.")[0] == "onsite"


@pytest.mark.parametrize("text,has", [
    ("TS/SCI clearance required", False), ("We write TS and Go", True), ("Start in Spring 2027", False),
])
def test_stack_false_friends(text, has):
    stack = extract(RawPost(id="x", source="hn", text=f"Acme | Engineer\n{text}")).stack
    assert bool({"typescript", "spring"} & set(stack)) == has


@pytest.mark.parametrize("name", ["Acme, Inc.", "ACME GmbH", "Acme Co., Ltd.", "acme b.v."])
def test_company_suffixes(name):
    assert norm_company(name) == "acme"


def test_suffix_word_inside_a_name_stays():
    assert norm_company("Co Op Labs") == "co op labs"
