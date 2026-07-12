from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import ActionId, TaskResultSubmission, TaskStatus, TaskView
from .security import generate_device_secret


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ControlStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS devices (
                    device_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    secret TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT
                );
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL REFERENCES devices(device_id),
                    action TEXT NOT NULL,
                    parameters_json TEXT NOT NULL,
                    requires_consent INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    delivered_at TEXT
                );
                CREATE TABLE IF NOT EXISTS results (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
                    status TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    error TEXT,
                    completed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS request_nonces (
                    device_id TEXT NOT NULL REFERENCES devices(device_id),
                    nonce TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    PRIMARY KEY (device_id, nonce)
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_device_status
                    ON tasks(device_id, status, created_at);
                CREATE INDEX IF NOT EXISTS idx_request_nonces_expiry
                    ON request_nonces(expires_at);
                """
            )
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def register_device(self, device_id: str, display_name: str) -> str:
        secret = generate_device_secret()
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO devices(device_id, display_name, secret, created_at) VALUES (?, ?, ?, ?)",
                    (device_id, display_name, secret, _utcnow().isoformat()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("device already exists") from exc
        return secret

    def get_device_secret(self, device_id: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute("SELECT secret FROM devices WHERE device_id = ?", (device_id,)).fetchone()
        return str(row["secret"]) if row else None

    def consume_request_nonce(
        self,
        device_id: str,
        nonce: str,
        *,
        retention_seconds: int = 180,
    ) -> bool:
        """Record a signed request nonce, returning false if it was already used."""
        now = _utcnow()
        expires_at = now + timedelta(seconds=retention_seconds)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM request_nonces WHERE expires_at <= ?",
                (now.isoformat(),),
            )
            try:
                connection.execute(
                    """INSERT INTO request_nonces(device_id, nonce, expires_at)
                    VALUES (?, ?, ?)""",
                    (device_id, nonce, expires_at.isoformat()),
                )
            except sqlite3.IntegrityError:
                return False
        return True

    def create_task(self, device_id: str, action: ActionId, parameters: dict[str, Any], requires_consent: bool, ttl_seconds: int) -> TaskView:
        if self.get_device_secret(device_id) is None:
            raise ValueError("unknown device")
        created_at = _utcnow()
        expires_at = created_at + timedelta(seconds=ttl_seconds)
        task_id = f"task-{uuid4().hex}"
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO tasks(task_id, device_id, action, parameters_json, requires_consent, status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (task_id, device_id, action.value, json.dumps(parameters, separators=(",", ":")), int(requires_consent), TaskStatus.QUEUED.value, created_at.isoformat(), expires_at.isoformat()),
            )
        return self.get_task(task_id)

    def claim_next_task(self, device_id: str) -> TaskView | None:
        now = _utcnow()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE tasks SET status = ? WHERE device_id = ? AND status = ? AND expires_at <= ?",
                (TaskStatus.EXPIRED.value, device_id, TaskStatus.QUEUED.value, now.isoformat()),
            )
            row = connection.execute(
                "SELECT task_id FROM tasks WHERE device_id = ? AND status = ? AND expires_at > ? ORDER BY created_at LIMIT 1",
                (device_id, TaskStatus.QUEUED.value, now.isoformat()),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE tasks SET status = ?, delivered_at = ? WHERE task_id = ? AND status = ?",
                (TaskStatus.DELIVERED.value, now.isoformat(), row["task_id"], TaskStatus.QUEUED.value),
            )
        return self.get_task(str(row["task_id"]))

    def save_result(self, task_id: str, device_id: str, submission: TaskResultSubmission) -> None:
        with self._connect() as connection:
            task = connection.execute("SELECT device_id FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if task is None or task["device_id"] != device_id:
                raise ValueError("task does not belong to device")
            connection.execute(
                "INSERT OR REPLACE INTO results(task_id, status, output_json, error, completed_at) VALUES (?, ?, ?, ?, ?)",
                (task_id, submission.status.value, json.dumps(submission.output, separators=(",", ":")), submission.error, submission.completed_at.isoformat()),
            )
            connection.execute("UPDATE tasks SET status = ? WHERE task_id = ?", (submission.status.value, task_id))

    def touch_device(self, device_id: str) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE devices SET last_seen_at = ? WHERE device_id = ?", (_utcnow().isoformat(), device_id))

    def get_task(self, task_id: str) -> TaskView:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if row is None:
                raise ValueError("task not found")
            result_row = connection.execute("SELECT * FROM results WHERE task_id = ?", (task_id,)).fetchone()
        result = None
        if result_row:
            result = TaskResultSubmission(
                status=TaskStatus(result_row["status"]),
                output=json.loads(result_row["output_json"]),
                error=result_row["error"],
                completed_at=datetime.fromisoformat(result_row["completed_at"]),
            )
        return TaskView(
            task_id=row["task_id"], device_id=row["device_id"], action=ActionId(row["action"]),
            parameters=json.loads(row["parameters_json"]), requires_consent=bool(row["requires_consent"]),
            status=TaskStatus(row["status"]), created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
            delivered_at=datetime.fromisoformat(row["delivered_at"]) if row["delivered_at"] else None,
            result=result,
        )
