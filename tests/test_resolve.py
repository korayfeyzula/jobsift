from app.models import Job
from app.resolve import cluster, golden, norm_company, score


def job(**kw):
    return Job(**{"company": "Northwind Labs", "title": "Senior Full-Stack Engineer", "regions": ["europe"], **kw})


def test_company_suffixes_and_case():
    assert norm_company("Northwind Labs Inc.") == norm_company("northwind labs") == "northwind labs"
    assert norm_company("Kontor GmbH") == "kontor"


def test_title_variants_merge():
    assert score(job(), job(title="Sr. Fullstack Engineer"))["score"] >= 0.75
    assert score(job(), job(title="Senior Full Stack Developer (Remote)"))["score"] >= 0.75


def test_different_level_never_merges():
    assert score(job(), job(title="Staff Full-Stack Engineer"))["score"] == 0


def test_similar_company_names_stay_apart():
    items = [("a", "hn", job(company="Acme Health", title="Backend Engineer")),
             ("b", "hn", job(company="Acme Robotics", title="Backend Engineer"))]
    clusters, pairs = cluster(items)
    assert len(clusters) == 2 and pairs == []


def test_golden_prefers_job_board_and_unions_stack():
    rec, prov = golden([("h", "hn", job(title="Sr. Fullstack Engineer", stack=["react"], salary_min=70000)),
                        ("g", "greenhouse", job(stack=["python"]))])
    assert rec.title == "Senior Full-Stack Engineer" and prov["title"] == "g"
    assert rec.salary_min == 70000 and prov["salary_min"] == "h"
    assert rec.stack == ["python", "react"]
