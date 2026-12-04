"""Persistent state in SQLite (standard library only).

Three jobs, all required by the brief:

1. `companies`   -- the master list, so "next week there will be a new file: your system adds
                    and updates, without duplicates and without overwriting good data".
2. `api_cache`   -- so "run it twice in a row: no duplicates and no unnecessary API calls".
3. `assignments` -- so an account a BDR already started is never handed to someone else later.

Why SQLite and not CSV/JSON: upsert-by-key and "have I seen this before" are exactly what a
database does well, and sqlite3 ships with Python so there is nothing to install.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    company_id TEXT PRIMARY KEY,
    record     TEXT NOT NULL,          -- the merged company as JSON
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_cache (
    cache_key  TEXT PRIMARY KEY,       -- "endpoint?params"
    status     INTEGER NOT NULL,       -- HTTP status we got (200, 404 ...)
    body       TEXT,                   -- response JSON, or NULL
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    company_id TEXT NOT NULL,
    week       TEXT NOT NULL,
    bdr        INTEGER NOT NULL,
    day        INTEGER NOT NULL,
    rank       INTEGER NOT NULL,
    PRIMARY KEY (company_id, week)
);
"""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # ---------------- api cache ----------------
    def cache_get(self, cache_key):
        row = self.conn.execute(
            "SELECT status, body FROM api_cache WHERE cache_key = ?", (cache_key,)
        ).fetchone()
        if row is None:
            return None
        return row["status"], (json.loads(row["body"]) if row["body"] else None)

    def cache_put(self, cache_key, status, body):
        self.conn.execute(
            "INSERT OR REPLACE INTO api_cache (cache_key, status, body, fetched_at) VALUES (?,?,?,?)",
            (cache_key, status, json.dumps(body, ensure_ascii=False) if body is not None else None,
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        self.conn.commit()

    # ---------------- master company list ----------------
    def all_companies(self):
        return {r["company_id"]: json.loads(r["record"])
                for r in self.conn.execute("SELECT company_id, record FROM companies")}

    def upsert_companies(self, companies, seen_at):
        """Insert new companies, update known ones. Caller has already merged the records."""
        added = updated = 0
        for company in companies:
            cid = company["company_id"]
            row = self.conn.execute(
                "SELECT first_seen FROM companies WHERE company_id = ?", (cid,)
            ).fetchone()
            payload = json.dumps(company, ensure_ascii=False, sort_keys=True)
            if row is None:
                self.conn.execute(
                    "INSERT INTO companies (company_id, record, first_seen, last_seen) VALUES (?,?,?,?)",
                    (cid, payload, seen_at, seen_at))
                added += 1
            else:
                self.conn.execute(
                    "UPDATE companies SET record = ?, last_seen = ? WHERE company_id = ?",
                    (payload, seen_at, cid))
                updated += 1
        self.conn.commit()
        return added, updated

    # ---------------- assignments ----------------
    def assignments_for_week(self, week):
        return {r["company_id"]: dict(r)
                for r in self.conn.execute("SELECT * FROM assignments WHERE week = ?", (week,))}

    def assignments_before_week(self, week):
        return {r["company_id"]: dict(r)
                for r in self.conn.execute("SELECT * FROM assignments WHERE week < ?", (week,))}

    def save_assignments(self, week, assignments):
        """Replace this week's assignments. Earlier weeks are never touched, so re-running the
        same week is idempotent while a later week still excludes everything already worked."""
        self.conn.execute("DELETE FROM assignments WHERE week = ?", (week,))
        self.conn.executemany(
            "INSERT INTO assignments (company_id, week, bdr, day, rank) VALUES (?,?,?,?,?)",
            [(a["company_id"], week, a["bdr"], a["day"], a["rank"]) for a in assignments])
        self.conn.commit()
