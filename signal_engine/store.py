"""SQLite store: one database for every client, keyed by client slug."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (client TEXT, run_at TEXT, stats TEXT);
CREATE TABLE IF NOT EXISTS accounts (
    client TEXT, domain TEXT, name TEXT, country TEXT, industry TEXT, employees INTEGER,
    sources TEXT, signal_types TEXT, top_signal TEXT, why_now TEXT, fit_score REAL,
    signal_score REAL, priority REAL, tier TEXT, disqualified TEXT, baseline INTEGER,
    signal_only INTEGER, PRIMARY KEY (client, domain));
CREATE TABLE IF NOT EXISTS contacts (
    client TEXT, domain TEXT, linkedin TEXT, first_name TEXT, last_name TEXT, title TEXT,
    persona TEXT, email TEXT, email_source TEXT, email_status TEXT, status_reason TEXT,
    phone TEXT, phone_source TEXT, channel TEXT, segment TEXT, opener TEXT, cost REAL,
    PRIMARY KEY (client, linkedin));
CREATE TABLE IF NOT EXISTS signals (client TEXT, domain TEXT, type TEXT, detail TEXT, date TEXT,
    source TEXT, points REAL, weight REAL);
CREATE TABLE IF NOT EXISTS enrichment_log (client TEXT, provider TEXT, kind TEXT, hit INTEGER,
    verified INTEGER, cost REAL);
CREATE TABLE IF NOT EXISTS email_results (client TEXT, cohort TEXT, email TEXT, domain TEXT, persona TEXT,
    industry TEXT, signal_type TEXT, tier TEXT, bounced INTEGER, replied INTEGER, positive INTEGER,
    meeting INTEGER, unsubscribed INTEGER);
CREATE TABLE IF NOT EXISTS call_results (client TEXT, cohort TEXT, phone TEXT, domain TEXT, persona TEXT,
    industry TEXT, signal_type TEXT, tier TEXT, disposition TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def clear_client(self, client: str, tables: tuple[str, ...]) -> None:
        for t in tables:
            self.db.execute(f"DELETE FROM {t} WHERE client = ?", (client,))

    def insert(self, table: str, rows: list[dict]) -> None:
        if not rows:
            return
        cols = list(rows[0])
        self.db.executemany(
            f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [tuple(json.dumps(r[c]) if isinstance(r[c], (list, dict)) else r[c] for c in cols) for r in rows])

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    def log_run(self, client: str, stats: dict) -> None:
        self.db.execute("INSERT INTO runs VALUES (?, ?, ?)", (client, now(), json.dumps(stats)))

    def last_run(self, client: str) -> dict:
        row = self.db.execute("SELECT stats FROM runs WHERE client = ? ORDER BY run_at DESC, rowid DESC LIMIT 1",
                              (client,)).fetchone()
        return json.loads(row["stats"]) if row else {}

    def commit(self) -> None:
        self.db.commit()
