from __future__ import annotations

import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from time import monotonic, sleep
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from .historical_savings import SCHEMA as HISTORICAL_SAVINGS_SCHEMA


def utc_now() -> datetime:
    return datetime.now(tz=timezone.utc)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    action_pin_hash TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    alerts_json TEXT NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS daily_aggregates (
    bucket_date TEXT PRIMARY KEY,
    stats_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor TEXT,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'warn',
    dismissed INTEGER NOT NULL DEFAULT 0,
    dismissed_by TEXT,
    dismissed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_samples_collected_at ON samples(collected_at);
CREATE INDEX IF NOT EXISTS idx_alert_events_dismissed_id ON alert_events(dismissed, id);
CREATE INDEX IF NOT EXISTS idx_alert_events_kind_resolved ON alert_events(kind, resolved_at);
CREATE INDEX IF NOT EXISTS idx_audit_log_id ON audit_log(id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            conn.executescript(HISTORICAL_SAVINGS_SCHEMA)
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise RuntimeError("SQLite WAL mode is required for concurrent telemetry and backups")

    def backup_to(self, destination: Path) -> None:
        """Create a transactionally consistent SQLite backup while the app is live."""
        if destination.resolve() == self.path.resolve():
            raise ValueError("Backup destination must not be the live database")
        destination.parent.mkdir(parents=True, exist_ok=True)
        deadline = monotonic() + 1800

        def progress(status: int, remaining: int, total: int) -> None:
            if monotonic() >= deadline:
                raise TimeoutError("Database backup exceeded 30 minutes; live data was not replaced")
            if status == sqlite3.SQLITE_OK:
                # backup(sleep=...) only sleeps on BUSY, not between successful
                # steps. Yield between chunks so telemetry writers can commit.
                sleep(0.005)

        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(destination)) as target:
                # Pin one WAL snapshot. Without this transaction, writes from
                # other connections restart a large incremental backup forever.
                source.execute("BEGIN")
                source.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
                source.backup(target, pages=256, progress=progress, sleep=0.05)
                source.rollback()

    def get_historical_savings(self, first_day: str, last_day: str) -> dict[str, Any]:
        with self.connect() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='historical_savings_adjustments'").fetchone():
                return {}
            rows = conn.execute('SELECT bucket_date,source_sha256,report_sha256,record_json FROM historical_savings_adjustments WHERE bucket_date>=? AND bucket_date<=?',
                                (first_day, last_day)).fetchall()
        return {row[0]: {'source_sha256': row[1], 'report_sha256': row[2], 'record': json.loads(row[3])} for row in rows}

    def ensure_default_admin(self, username: str, password_hash: str, pin_hash: str | None = None) -> None:
        now = utc_now().isoformat()
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if existing:
                return
            conn.execute(
                """
                INSERT INTO users(username, password_hash, role, action_pin_hash, created_at, updated_at)
                VALUES(?, ?, 'admin', ?, ?, ?)
                """,
                (username, password_hash, pin_hash, now, now),
            )

    def list_users(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT id, username, role, created_at, updated_at FROM users ORDER BY username").fetchall()
        return [dict(row) for row in rows]

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None

    def get_user_by_token(self, token: str) -> dict[str, Any] | None:
        now = utc_now().isoformat()
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT users.*
                FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token = ? AND sessions.expires_at > ?
                """,
                (token, now),
            ).fetchone()
        return dict(row) if row else None

    def create_session(self, user_id: int, lifetime_hours: int = 24) -> str:
        token = secrets.token_urlsafe(32)
        now = utc_now()
        expires_at = now + timedelta(hours=lifetime_hours)
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES(?, ?, ?, ?)",
                (token, user_id, now.isoformat(), expires_at.isoformat()),
            )
        return token

    def delete_session(self, token: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def create_user(self, username: str, password_hash: str, role: str, pin_hash: str | None = None) -> None:
        now = utc_now().isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO users(username, password_hash, role, action_pin_hash, created_at, updated_at)
                VALUES(?, ?, ?, ?, ?, ?)
                """,
                (username, password_hash, role, pin_hash, now, now),
            )

    def delete_user(self, user_id: int) -> bool:
        with self.connect() as conn:
            cursor = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return cursor.rowcount > 0

    def update_user_secrets(
        self,
        username: str,
        *,
        password_hash: str | None = None,
        pin_hash: str | None = None,
    ) -> None:
        if password_hash is None and pin_hash is None:
            return
        now = utc_now().isoformat()
        assignments: list[str] = []
        values: list[Any] = []
        if password_hash is not None:
            assignments.append("password_hash = ?")
            values.append(password_hash)
        if pin_hash is not None:
            assignments.append("action_pin_hash = ?")
            values.append(pin_hash)
        assignments.append("updated_at = ?")
        values.append(now)
        values.append(username)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE users SET {', '.join(assignments)} WHERE username = ?",
                values,
            )

    def store_sample(self, collected_at: str, metrics: dict[str, Any], alerts: dict[str, Any], stale: bool) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO samples(collected_at, metrics_json, alerts_json, stale) VALUES(?, ?, ?, ?)",
                (collected_at, json.dumps(metrics), json.dumps(alerts), int(stale)),
            )

    def get_recent_samples(self, since: datetime) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT collected_at, metrics_json, alerts_json, stale FROM samples WHERE collected_at >= ? ORDER BY collected_at ASC",
                (since.isoformat(),),
            ).fetchall()
        return [
            {
                "collected_at": row["collected_at"],
                "metrics": json.loads(row["metrics_json"]),
                "alerts": json.loads(row["alerts_json"]),
                "stale": bool(row["stale"]),
            }
            for row in rows
        ]

    def get_samples_between(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT collected_at, metrics_json, alerts_json, stale
                FROM samples
                WHERE collected_at >= ? AND collected_at < ?
                ORDER BY collected_at ASC
                """,
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        return [
            {
                "collected_at": row["collected_at"],
                "metrics": json.loads(row["metrics_json"]),
                "alerts": json.loads(row["alerts_json"]),
                "stale": bool(row["stale"]),
            }
            for row in rows
        ]

    def iter_samples_between(self, start: datetime, end: datetime) -> Iterator[dict[str, Any]]:
        with self.connect() as conn:
            cursor = conn.execute(
                "SELECT collected_at, metrics_json, stale FROM samples WHERE collected_at >= ? AND collected_at < ? ORDER BY collected_at ASC, id ASC",
                (start.isoformat(), end.isoformat()),
            )
            while rows := cursor.fetchmany(1000):
                for row in rows:
                    yield {"collected_at": row["collected_at"], "metrics": json.loads(row["metrics_json"]), "stale": bool(row["stale"])}

    def get_latest_sample(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT collected_at, metrics_json, alerts_json, stale FROM samples ORDER BY collected_at DESC LIMIT 1"
            ).fetchone()
        if not row:
            return None
        return {
            "collected_at": row["collected_at"],
            "metrics": json.loads(row["metrics_json"]),
            "alerts": json.loads(row["alerts_json"]),
            "stale": bool(row["stale"]),
        }

    def upsert_daily_aggregate(self, bucket_date: str, stats: dict[str, Any]) -> None:
        now = utc_now().isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_aggregates(bucket_date, stats_json, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(bucket_date) DO UPDATE SET stats_json=excluded.stats_json, updated_at=excluded.updated_at
                """,
                (bucket_date, json.dumps(stats), now),
            )

    def get_daily_aggregates(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT bucket_date, stats_json, updated_at FROM daily_aggregates ORDER BY bucket_date ASC").fetchall()
        return [
            {"bucket_date": row["bucket_date"], "stats": json.loads(row["stats_json"]), "updated_at": row["updated_at"]}
            for row in rows
        ]

    def set_setting(self, key: str, value: dict[str, Any] | str | int | float | bool) -> None:
        payload = value if isinstance(value, str) else json.dumps(value)
        now = utc_now().isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings(key, value, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, payload, now),
            )

    def set_settings(self, values: dict[str, dict[str, Any] | list[Any] | str | int | float | bool]) -> None:
        """Update related settings in one transaction."""
        now = utc_now().isoformat()
        with self.connect() as conn:
            for key, value in values.items():
                payload = value if isinstance(value, str) else json.dumps(value)
                conn.execute(
                    """
                    INSERT INTO settings(key, value, updated_at)
                    VALUES(?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                    """,
                    (key, payload, now),
                )

    def get_setting(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def record_audit_event(self, actor: str | None, action: str, status: str, details: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO audit_log(created_at, actor, action, status, details_json) VALUES(?, ?, ?, ?, ?)",
                (utc_now().isoformat(), actor, action, status, json.dumps(details)),
            )

    def list_audit_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT created_at, actor, action, status, details_json FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "created_at": row["created_at"],
                "actor": row["actor"],
                "action": row["action"],
                "status": row["status"],
                "details": json.loads(row["details_json"]),
            }
            for row in rows
        ]

    # ── Alert events ───────────────────────────────────────────

    def insert_alert_event(self, kind: str, title: str, detail: str, severity: str = "warn") -> int:
        now = utc_now().isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO alert_events(created_at, kind, title, detail, severity) VALUES(?, ?, ?, ?, ?)",
                (now, kind, title, detail, severity),
            )
            return cursor.lastrowid  # type: ignore[return-value]

    def resolve_alert_event(self, kind: str) -> None:
        now = utc_now().isoformat()
        with self.connect() as conn:
            conn.execute(
                "UPDATE alert_events SET resolved_at = ? WHERE kind = ? AND resolved_at IS NULL",
                (now, kind),
            )

    def get_open_alert_by_kind(self, kind: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM alert_events WHERE kind = ? AND resolved_at IS NULL ORDER BY id DESC LIMIT 1",
                (kind,),
            ).fetchone()
        return dict(row) if row else None

    def list_alert_events(self, limit: int = 100, include_dismissed: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if include_dismissed:
                rows = conn.execute(
                    "SELECT * FROM alert_events ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM alert_events WHERE dismissed = 0 ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(row) for row in rows]

    def dismiss_alert_event(self, event_id: int, dismissed_by: str | None = None) -> bool:
        now = utc_now().isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                "UPDATE alert_events SET dismissed = 1, dismissed_by = ?, dismissed_at = ? WHERE id = ?",
                (dismissed_by, now, event_id),
            )
            return cursor.rowcount > 0

    def dismiss_all_alert_events(self, dismissed_by: str | None = None) -> int:
        now = utc_now().isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                "UPDATE alert_events SET dismissed = 1, dismissed_by = ?, dismissed_at = ? WHERE dismissed = 0",
                (dismissed_by, now),
            )
            return cursor.rowcount
