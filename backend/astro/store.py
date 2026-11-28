from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class SQLiteStore:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS knowledge ("
                "key TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS device_nonces ("
                "device_id TEXT NOT NULL, nonce TEXT NOT NULL, seen_at REAL NOT NULL, "
                "PRIMARY KEY (device_id, nonce))"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS knowledge_sync ("
                "key TEXT PRIMARY KEY, payload TEXT NOT NULL, queued_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS device_credentials ("
                "device_id TEXT PRIMARY KEY, secret TEXT NOT NULL, user_id TEXT NOT NULL, "
                "scopes TEXT NOT NULL, targets TEXT NOT NULL, actions TEXT NOT NULL, "
                "expires_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS rate_limits ("
                "subject TEXT PRIMARY KEY, count INTEGER NOT NULL, window_start REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS security_blocks ("
                "subject TEXT PRIMARY KEY, reason TEXT NOT NULL, blocked_until REAL NOT NULL, "
                "strikes INTEGER NOT NULL, updated_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS security_alerts ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, severity TEXT NOT NULL, "
                "subject TEXT NOT NULL, event TEXT NOT NULL, detail TEXT, "
                "emailed INTEGER NOT NULL, created_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS code_findings ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, severity TEXT NOT NULL, "
                "file TEXT NOT NULL, line INTEGER NOT NULL, rule TEXT NOT NULL, "
                "detail TEXT NOT NULL, created_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS audit_events ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, device_id TEXT, "
                "event TEXT NOT NULL, detail TEXT, created_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS conversation_messages ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL, "
                "session_id TEXT NOT NULL, role TEXT NOT NULL, "
                "text TEXT NOT NULL, created_at REAL NOT NULL)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS conversation_messages_lookup "
                "ON conversation_messages(subject, session_id, id)"
            )
            connection.execute(
                "DELETE FROM conversation_messages WHERE created_at < ?",
                (time.time() - 30 * 24 * 60 * 60,),
            )

    def get(self, key: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM knowledge WHERE key = ?", (key,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def put(self, key: str, payload: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO knowledge (key, payload, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET payload=excluded.payload, "
                "updated_at=excluded.updated_at",
                (key, json.dumps(payload, ensure_ascii=False), time.time()),
            )

    def delete_knowledge(self, key: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM knowledge WHERE key = ?", (key,))

    def queue_knowledge_sync(self, key: str, payload: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO knowledge_sync (key, payload, queued_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET payload=excluded.payload, "
                "queued_at=excluded.queued_at",
                (key, json.dumps(payload, ensure_ascii=False), time.time()),
            )

    def get_queued_knowledge_sync(self, key: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM knowledge_sync WHERE key = ?", (key,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def put_device_credential(self, device_id: str, secret: str, user_id: str,
                              expires_at: float, scopes: tuple[str, ...],
                              targets: tuple[str, ...], actions: tuple[str, ...]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO device_credentials "
                "(device_id, secret, user_id, scopes, targets, actions, expires_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(device_id) DO UPDATE SET secret=excluded.secret, "
                "user_id=excluded.user_id, scopes=excluded.scopes, targets=excluded.targets, "
                "actions=excluded.actions, expires_at=excluded.expires_at",
                (device_id, secret, user_id, json.dumps(scopes), json.dumps(targets),
                 json.dumps(actions), expires_at),
            )

    def get_device_credential(self, device_id: str) -> dict[str, Any] | None:
        now = time.time()
        with self._connect() as connection:
            connection.execute("DELETE FROM device_credentials WHERE expires_at < ?", (now,))
            row = connection.execute(
                "SELECT * FROM device_credentials WHERE device_id = ?", (device_id,)
            ).fetchone()
        if row is None:
            return None
        return {
            "secret": row["secret"],
            "user_id": row["user_id"],
            "scopes": json.loads(row["scopes"]),
            "targets": json.loads(row["targets"]),
            "actions": json.loads(row["actions"]),
            "expires_at": row["expires_at"],
        }

    def revoke_user_credentials(self, user_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM device_credentials WHERE user_id = ?", (user_id,))

    def check_rate_limit(self, subject: str, *, limit: int = 30,
                         window_seconds: int = 60) -> bool:
        now = time.time()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT count, window_start FROM rate_limits WHERE subject = ?", (subject,)
            ).fetchone()
            if row is None or now - row["window_start"] >= window_seconds:
                connection.execute(
                    "INSERT INTO rate_limits (subject, count, window_start) VALUES (?, 1, ?) "
                    "ON CONFLICT(subject) DO UPDATE SET count=1, window_start=?",
                    (subject, now, now),
                )
                return True
            if row["count"] >= limit:
                return False
            connection.execute(
                "UPDATE rate_limits SET count=count+1 WHERE subject = ?", (subject,)
            )
        return True

    def audit(self, event: str, *, user_id: str | None = None,
              device_id: str | None = None, detail: str | None = None) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO audit_events (user_id, device_id, event, detail, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, device_id, event, detail, time.time()),
            )

    def is_security_blocked(self, subject: str) -> tuple[bool, str]:
        now = time.time()
        with self._connect() as connection:
            connection.execute("DELETE FROM security_blocks WHERE blocked_until < ?", (now,))
            row = connection.execute(
                "SELECT reason, blocked_until FROM security_blocks WHERE subject = ?", (subject,)
            ).fetchone()
        if row is None:
            return False, ""
        return True, row["reason"]

    def register_security_strike(self, subject: str, reason: str) -> tuple[int, float]:
        now = time.time()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT strikes FROM security_blocks WHERE subject = ?", (subject,)
            ).fetchone()
            strikes = (row["strikes"] if row else 0) + 1
            block_seconds = min(3600, 60 * (2 ** max(0, strikes - 1)))
            blocked_until = now + block_seconds
            connection.execute(
                "INSERT INTO security_blocks (subject, reason, blocked_until, strikes, updated_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(subject) DO UPDATE SET "
                "reason=excluded.reason, blocked_until=excluded.blocked_until, "
                "strikes=excluded.strikes, updated_at=excluded.updated_at",
                (subject, reason, blocked_until, strikes, now),
            )
        return strikes, blocked_until

    def record_security_alert(self, severity: str, subject: str, event: str,
                              detail: str, emailed: bool) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO security_alerts (severity, subject, event, detail, emailed, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (severity, subject, event, detail, int(emailed), time.time()),
            )
            return int(cursor.lastrowid)

    def replace_code_findings(self, findings: list[dict[str, Any]]) -> None:
        now = time.time()
        with self._connect() as connection:
            connection.execute("DELETE FROM code_findings")
            connection.executemany(
                "INSERT INTO code_findings (severity, file, line, rule, detail, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(finding["severity"], finding["file"], finding["line"], finding["rule"],
                  finding["detail"], now) for finding in findings],
            )

    def admin_snapshot(self) -> dict[str, Any]:
        with self._connect() as connection:
            audit = [dict(row) for row in connection.execute(
                "SELECT * FROM audit_events ORDER BY created_at DESC LIMIT 100"
            ).fetchall()]
            alerts = [dict(row) for row in connection.execute(
                "SELECT * FROM security_alerts ORDER BY created_at DESC LIMIT 100"
            ).fetchall()]
            blocks = [dict(row) for row in connection.execute(
                "SELECT * FROM security_blocks ORDER BY blocked_until DESC LIMIT 100"
            ).fetchall()]
            findings = [dict(row) for row in connection.execute(
                "SELECT * FROM code_findings ORDER BY severity DESC, file, line LIMIT 200"
            ).fetchall()]
        return {"audit": audit, "alerts": alerts, "blocks": blocks, "findings": findings}

    def clear_queued_knowledge_sync(self, key: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM knowledge_sync WHERE key = ?", (key,))

    def append_conversation(self, subject: str, session_id: str,
                            role: str, text: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO conversation_messages "
                "(subject, session_id, role, text, created_at) VALUES (?, ?, ?, ?, ?)",
                (subject, session_id, role, text, time.time()),
            )
            connection.execute(
                "DELETE FROM conversation_messages "
                "WHERE id IN ("
                "SELECT id FROM conversation_messages "
                "WHERE subject = ? AND session_id = ? "
                "ORDER BY id DESC LIMIT -1 OFFSET 100"
                ")",
                (subject, session_id),
            )

    def get_conversation(self, subject: str, session_id: str,
                         limit: int = 20) -> list[dict[str, str]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT role, text FROM conversation_messages "
                "WHERE subject = ? AND session_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (subject, session_id, limit),
            ).fetchall()
        return [
            {"role": row["role"], "text": row["text"]}
            for row in reversed(rows)
        ]

    def clear_conversation(self, subject: str, session_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM conversation_messages "
                "WHERE subject = ? AND session_id = ?",
                (subject, session_id),
            )

    def claim_nonce(self, device_id: str, nonce: str, *, max_age_seconds: int = 120) -> bool:
        now = time.time()
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM device_nonces WHERE seen_at < ?", (now - max_age_seconds,)
            )
            try:
                connection.execute(
                    "INSERT INTO device_nonces (device_id, nonce, seen_at) VALUES (?, ?, ?)",
                    (device_id, nonce, now),
                )
            except sqlite3.IntegrityError:
                return False
        return True
