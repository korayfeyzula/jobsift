import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

from .clean import content_hash, to_text
from .models import Job, RawPost

PATH = os.environ.get("JOBSIFT_DB", os.path.join(os.path.dirname(__file__), "..", "data", "jobsift.db"))
MAX_POSTS = int(os.environ.get("JOBSIFT_MAX_POSTS", "300"))
MAX_TEXT = 30_000
_lock = threading.Lock()
_conn = sqlite3.connect(PATH, check_same_thread=False, isolation_level=None)
_conn.row_factory = sqlite3.Row
_conn.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS posts (id TEXT PRIMARY KEY, source TEXT, url TEXT, company_hint TEXT, title_hint TEXT,
  text TEXT, hash TEXT, created REAL);
CREATE TABLE IF NOT EXISTS tasks (post_id TEXT PRIMARY KEY, status TEXT, attempts INT DEFAULT 0, worker TEXT,
  lease_until REAL DEFAULT 0, next_run_at REAL DEFAULT 0, error TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS results (post_id TEXT PRIMARY KEY, job TEXT, checks TEXT, usage TEXT, timings TEXT,
  extractor TEXT, dup_of TEXT);
CREATE INDEX IF NOT EXISTS tasks_ready ON tasks(status, next_run_at);
CREATE INDEX IF NOT EXISTS posts_hash ON posts(hash);
""")


def q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        return _conn.execute(sql, args).fetchall()


def version() -> int:
    """Changes whenever any row does, so readers can cache derived views."""
    return _conn.total_changes


@contextmanager
def _transaction():
    _conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        _conn.execute("ROLLBACK")
        raise
    _conn.execute("COMMIT")


def _make_room() -> bool:
    n = _conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
    if n < MAX_POSTS:
        return True
    old = [r[0] for r in _conn.execute("""SELECT post_id FROM tasks WHERE status IN ('done','dead')
        ORDER BY updated LIMIT ?""", (n - MAX_POSTS + 1,))]
    for pid in old:
        for table, col in (("posts", "id"), ("tasks", "post_id"), ("results", "post_id")):
            _conn.execute(f"DELETE FROM {table} WHERE {col}=?", (pid,))
    return n - len(old) < MAX_POSTS


def add_post(p: RawPost) -> bool:
    text = p.text[:MAX_TEXT]
    h = content_hash(to_text(text))
    with _lock:
        if _conn.execute("SELECT 1 FROM posts WHERE id=?", (p.id,)).fetchone() or not _make_room():
            return False
        with _transaction():
            _conn.execute("INSERT INTO posts VALUES (?,?,?,?,?,?,?,?)",
                          (p.id, p.source, p.url, p.company_hint, p.title_hint, text, h, time.time()))
            _conn.execute("INSERT INTO tasks (post_id, status, updated) VALUES (?, 'queued', ?)", (p.id, time.time()))
        return True


def original_of(post_id: str) -> str | None:
    """An earlier post with the same cleaned text that has not been given up on."""
    r = q("""SELECT p.id FROM posts p JOIN posts me ON me.id=? JOIN tasks t ON t.post_id = p.id
        WHERE p.hash = me.hash AND p.rowid < me.rowid AND t.status <> 'dead' ORDER BY p.rowid LIMIT 1""", (post_id,))
    return r[0]["id"] if r else None


def renew(post_id: str, worker: str, lease_s: float) -> None:
    q("UPDATE tasks SET lease_until=? WHERE post_id=? AND worker=? AND status='running'",
      (time.time() + lease_s, post_id, worker))


def claim(worker: str, lease_s: float) -> dict | None:
    """Take the next ready task, or one whose worker died (lease ran out). A takeover counts as a try."""
    now = time.time()
    with _lock, _transaction():
        r = _conn.execute("""SELECT post_id, attempts, status, worker FROM tasks
            WHERE (status IN ('queued','retry') AND next_run_at <= ?) OR (status='running' AND lease_until < ?)
            ORDER BY next_run_at, rowid LIMIT 1""", (now, now)).fetchone()
        if r is None:
            return None
        recovered = r["status"] == "running"
        attempts = r["attempts"] + recovered
        _conn.execute("UPDATE tasks SET status='running', worker=?, lease_until=?, attempts=?, updated=? WHERE post_id=?",
                      (worker, now + lease_s, attempts, now, r["post_id"]))
        return {"post_id": r["post_id"], "attempts": attempts, "recovered_from": r["worker"] if recovered else None}


def set_task(post_id: str, **kv) -> None:
    kv["updated"] = time.time()
    cols = ", ".join(f"{k}=?" for k in kv)
    q(f"UPDATE tasks SET {cols} WHERE post_id=?", (*kv.values(), post_id))


def finish(post_id: str, worker: str, **kv) -> bool:
    """Write the outcome only if this worker still owns the task."""
    kv = {**kv, "worker": None, "updated": time.time()}
    cols = ", ".join(f"{k}=?" for k in kv)
    with _lock:
        return _conn.execute(f"UPDATE tasks SET {cols} WHERE post_id=? AND worker=? AND status='running'",
                             (*kv.values(), post_id, worker)).rowcount == 1


def get_post(post_id: str) -> RawPost | None:
    rows = q("SELECT * FROM posts WHERE id=?", (post_id,))
    if not rows:
        return None
    r = rows[0]
    return RawPost(id=r["id"], source=r["source"], url=r["url"], company_hint=r["company_hint"],
                   title_hint=r["title_hint"], text=r["text"])


def save_result(post_id: str, job: Job | None, checks: list, usage: dict, timings: dict, extractor: str,
                worker: str, dup_of: str | None = None) -> None:
    q("INSERT OR REPLACE INTO results SELECT ?,?,?,?,?,?,? WHERE EXISTS "
      "(SELECT 1 FROM tasks WHERE post_id=? AND worker=? AND status='running')",
      (post_id, job.model_dump_json() if job else None, json.dumps(checks), json.dumps(usage), json.dumps(timings),
       extractor, dup_of, post_id, worker))


def results() -> list[sqlite3.Row]:
    return q("SELECT r.*, p.source, p.url, p.text FROM results r JOIN posts p ON p.id = r.post_id ORDER BY p.rowid")


def reset() -> None:
    q("DELETE FROM posts")
    q("DELETE FROM tasks")
    q("DELETE FROM results")
