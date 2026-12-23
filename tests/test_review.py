import asyncio
import time

import pytest

from app import db, demo, sources
from app.clean import content_hash, to_text
from app.extract_rules import salary
from app.models import Job, RawPost
from app.resolve import cluster, golden, score
from app.validate import check

POST = RawPost(id="p", source="hn", text="Acme | Backend Engineer | Remote\nSalary $30k-$40k. Founded 2019.")


def job(title="Software Engineer", **kw):
    return Job(company="Acme", title=title, **kw)


@pytest.mark.parametrize("a,b", [
    ("Senior Software Engineer", "Senior Staff Software Engineer"),
    ("Software Engineer", "Software Engineer II"),
    ("Software Engineer - Query Engines", "Software Engineer - Defense"),
    ("Forward Deployed Software Engineer", "Forward Deployed Security Engineer"),
    ("Senior Backend Software Engineer - Infrastructure", "Senior Software Engineer, Network Infrastructure"),
])
def test_different_titles_stay_apart(a, b):
    assert score(job(a), job(b))["score"] < 0.75


def test_a_generic_title_does_not_chain_different_jobs():
    titles = ["Software Engineer - Query Engines", "Software Engineer", "Software Engineer - Defense"]
    clusters, _ = cluster([(str(i), "lever", job(t)) for i, t in enumerate(titles)])
    assert len(clusters) == 3


def test_one_posting_per_country_still_merges():
    assert score(job("Staff Engineer | Spain | Remote"), job("Staff Engineer | UK | Remote"))["score"] >= 0.75


def test_golden_takes_the_salary_from_one_post():
    rec, prov = golden([("g", "greenhouse", job(salary_min=100, currency="EUR", period="hour")),
                        ("h", "hn", job(salary_min=90000, salary_max=120000, currency="USD", period="year"))])
    assert (rec.salary_max, rec.currency, prov["salary_min"]) == (None, "EUR", "g")


@pytest.mark.parametrize("evidence", [{}, {"salary": ""}, {"salary": "Salary"}, {"salary_min": "$150k"}])
def test_salary_without_a_real_quote_is_dropped(evidence):
    j = job(salary_min=150000, salary_max=150000, currency="USD", period="year", evidence=dict(evidence))
    check(j, POST)
    assert j.salary_min is None and j.currency is None


def test_junk_from_a_model_does_not_reach_the_record():
    j = job(salary_min=30000, currency="<img src=x>", period="year", regions=["<b>", "eu"], stack=["<i>"],
            evidence={"salary": "$30k-$40k"})
    check(j, POST)
    assert (j.currency, j.salary_min, j.regions, j.stack) == (None, None, ["eu"], [])


@pytest.mark.parametrize("text", ["Pay range: MXN $660,000 – $755,200 annually", "$660,000 MXN per year"])
def test_pesos_are_not_dollars(text):
    assert salary(text) == {}


def test_bare_angle_brackets_are_not_tags():
    assert to_text("latency &lt;100ms and uptime &gt;99%") == "latency <100ms and uptime >99%"


def test_c_plus_plus_and_c_sharp_are_not_exact_copies():
    assert content_hash("C++ Engineer") != content_hash("C# Engineer")


def test_stale_worker_cannot_overwrite_the_new_owner():
    db.reset()
    db.add_post(RawPost(id="x", source="hn", text="t"))
    db.claim("w1", lease_s=0.05)
    time.sleep(0.1)
    assert db.claim("w2", lease_s=5)["attempts"] == 1
    db.save_result("x", None, [], {}, {}, "stale", "w1")
    assert not db.results()
    db.save_result("x", None, [], {}, {}, "rules", "w2")
    assert not db.finish("x", "w1", status="retry")
    assert db.finish("x", "w2", status="done")
    assert not db.finish("x", "w1", status="dead")
    assert db.q("SELECT status FROM tasks")[0]["status"] == "done"
    assert [r["extractor"] for r in db.results()] == ["rules"]


def test_a_second_demo_start_is_ignored(monkeypatch):
    class Playing:
        def done(self):
            return False

    playing = Playing()
    monkeypatch.setattr(demo, "_task", playing)
    demo.play()
    assert demo._task is playing


def test_remoteok_encoding_is_repaired(monkeypatch):
    async def fake(url):
        garbled = "Pay $90,000 – $100,000".encode().decode("latin-1")
        return [{}, {"id": 1, "position": "Backend Engineer", "company": "Zürich AG", "description": garbled}]

    monkeypatch.setattr(sources, "_get", fake)
    post = asyncio.run(sources.remoteok(1))[0]
    assert "$90,000 – $100,000" in post.text and post.company_hint == "Zürich AG"
