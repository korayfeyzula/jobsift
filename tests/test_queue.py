import time

from app import db
from app.models import RawPost


def setup_function():
    db.reset()


def test_add_is_idempotent():
    p = RawPost(id="x", source="hn", text="t")
    assert db.add_post(p) and not db.add_post(p)
    assert len(db.q("SELECT * FROM tasks")) == 1


def test_claim_once_then_lease_takeover():
    db.add_post(RawPost(id="x", source="hn", text="t"))
    first = db.claim("w1", lease_s=0.2)
    assert first["post_id"] == "x" and first["recovered_from"] is None
    assert db.claim("w2", lease_s=5) is None
    time.sleep(0.3)
    second = db.claim("w2", lease_s=5)
    assert second["post_id"] == "x" and second["recovered_from"] == "w1"


def test_retry_waits_for_backoff():
    db.add_post(RawPost(id="x", source="hn", text="t"))
    db.claim("w1", 5)
    db.set_task("x", status="retry", attempts=1, worker=None, next_run_at=time.time() + 0.3)
    assert db.claim("w1", 5) is None
    time.sleep(0.35)
    assert db.claim("w1", 5)["post_id"] == "x"


def test_renewed_lease_is_not_taken_over():
    db.add_post(RawPost(id="x", source="hn", text="t"))
    db.claim("w1", lease_s=0.1)
    db.renew("x", "w1", 5)
    time.sleep(0.15)
    assert db.claim("w2", 5) is None


def test_exact_copy_points_at_the_earlier_post_in_any_order():
    db.add_post(RawPost(id="a", source="hn", text="<p>Same  text</p>"))
    db.add_post(RawPost(id="b", source="hn", text="same text"))
    assert db.original_of("b") == "a" and db.original_of("a") is None
    db.set_task("a", status="dead")
    assert db.original_of("b") is None


def test_database_stays_bounded(monkeypatch):
    monkeypatch.setattr(db, "MAX_POSTS", 3)
    for i in range(3):
        assert db.add_post(RawPost(id=f"p{i}", source="hn", text=str(i)))
    assert not db.add_post(RawPost(id="p3", source="hn", text="3")), "nothing finished, so nothing to evict"
    db.set_task("p0", status="done")
    assert db.add_post(RawPost(id="p3", source="hn", text="3"))
    assert [r["id"] for r in db.q("SELECT id FROM posts ORDER BY rowid")] == ["p1", "p2", "p3"]


def test_result_for_a_reset_post_is_not_stored():
    db.save_result("gone", None, [], {}, {}, "rules", "w1")
    assert db.q("SELECT * FROM results") == []
