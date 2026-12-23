import time

import pytest
from fastapi.testclient import TestClient

from app import db, demo, evals, guard, sources
from app.main import app
from app.models import RawPost
from app.workers import settings


@pytest.fixture
def client():
    guard._last.clear()
    guard._recent.clear()
    with TestClient(app) as c:
        assert c.post("/api/reset").status_code == 200
        guard._last.clear()
        settings.pace = 0.0
        yield c
    settings.pace = 0.35


def drain(client, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        s = client.get("/api/state").json()
        if not s["demo"] and s["counts"] and not {"queued", "running", "retry"} & set(s["counts"]):
            return s
        time.sleep(0.2)
    raise AssertionError("queue never drained")


def test_samples_merge_across_sources(client):
    client.post("/api/samples")
    s = drain(client)
    assert s["exact_dups"] == 1 and max(len(c["members"]) for c in s["clusters"]) == 3


def test_demo_recovers_a_killed_worker_and_restores_settings(client):
    assert client.post("/api/demo").status_code == 200
    assert client.post("/api/reset").status_code == 409
    s = drain(client, 60)
    assert s["stats"] == {"retries": 3, "recovered": 1} and s["counts"]["dead"] == 1
    assert s["settings"]["pace"] == 0.0


def test_fetch_falls_back_to_samples_when_offline(client, monkeypatch):
    async def down(limit):
        raise OSError("no network")

    monkeypatch.setitem(sources.SOURCES, "hn", down)
    client.post("/api/run", json={"sources": ["hn", "hn"]})
    s = drain(client)
    assert sum(s["counts"].values()) == len(demo.samples("hn"))


def test_limits(client):
    assert client.post("/api/reset").status_code == 200
    again = client.post("/api/reset")
    assert again.status_code == 429 and again.headers["retry-after"]
    assert client.post("/api/run", json={"sources": ["hn"] * 9}).status_code == 422
    codes = [client.post("/api/settings", json={"pace": 99}).status_code for _ in range(60)]
    assert 429 in codes and settings.pace == 1.5


def test_public_mode_offers_only_rules(client, monkeypatch):
    monkeypatch.setattr(evals, "PUBLIC", True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    assert client.get("/api/state").json()["modes"] == ["rules"]
    assert client.post("/api/settings", json={"extractor": "claude"}).status_code == 400
    assert client.get("/api/eval?mode=claude").status_code == 400


def test_samples_hold_no_contact_details():
    text = " ".join(p.text for p in demo.samples())
    assert "@" not in text and db.MAX_POSTS > len(demo.samples())


def test_a_post_that_keeps_losing_its_worker_is_dead_lettered(client):
    db.add_post(RawPost(id="poison", source="hn", text="Acme | Engineer"))
    db.q("UPDATE tasks SET status='running', worker='gone', lease_until=0, attempts=2 WHERE post_id='poison'")
    s = drain(client)
    assert s["counts"] == {"dead": 1} and "worker died" in s["dead"][0]["error"]
