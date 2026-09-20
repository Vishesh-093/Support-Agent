from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .models import (
    ActionId,
    CreateTicketRequest,
    DeviceView,
    TaskResultSubmission,
    TaskStatus,
    TaskView,
    TicketSeverity,
    TicketStatus,
    TicketView,
)
from .security import derive_device_secret, generate_salt


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ControlStore:
    def __init__(self, path: str | Path, master_key: str) -> None:
        if len(master_key) < 32:
            raise ValueError("master key must be at least 32 characters")
        self.path = Path(path)
        self.master_key = master_key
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
                PRAGMA foreign_keys=ON;
                CREATE TABLE IF NOT EXISTS devices (
                    device_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    secret_salt TEXT NOT NULL,
                    secret_version INTEGER NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT
                );
                CREATE TABLE IF NOT EXISTS device_nonces (
                    device_id TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    used_at TEXT NOT NULL,
                    PRIMARY KEY(device_id, nonce)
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
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL REFERENCES devices(device_id),
                    user_request TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stop_reason TEXT NOT NULL,
                    user_message TEXT NOT NULL,
                    it_summary TEXT NOT NULL,
                    diagnostics_json TEXT NOT NULL,
                    attempted_actions_json TEXT NOT NULL,
                    error_log_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    forwarded_at TEXT,
                    forward_error TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_device_status ON tasks(device_id, status, created_at);
                CREATE INDEX IF NOT EXISTS idx_tickets_device_status ON tickets(device_id, status, created_at);
                """
            )
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def register_device(self, device_id: str, display_name: str) -> tuple[str, int]:
        salt = generate_salt()
        version = 1
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO devices(device_id, display_name, secret_salt, secret_version, created_at) VALUES (?, ?, ?, ?, ?)",
                    (device_id, display_name, salt, version, _utcnow().isoformat()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("device already exists") from exc
        return derive_device_secret(self.master_key, device_id, salt, version), version

    def _device_row(self, device_id: str) -> sqlite3.Row | None:
        with self._connect() as connection:
            return connection.execute("SELECT * FROM devices WHERE device_id = ?", (device_id,)).fetchone()

    def get_device_secret(self, device_id: str, *, allow_revoked: bool = False) -> str | None:
        row = self._device_row(device_id)
        if not row or (row["revoked"] and not allow_revoked):
            return None
        return derive_device_secret(self.master_key, device_id, row["secret_salt"], row["secret_version"])

    def list_devices(self) -> list[DeviceView]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM devices ORDER BY created_at").fetchall()
        return [
            DeviceView(
                device_id=row["device_id"],
                display_name=row["display_name"],
                secret_version=row["secret_version"],
                revoked=bool(row["revoked"]),
                created_at=datetime.fromisoformat(row["created_at"]),
                last_seen_at=datetime.fromisoformat(row["last_seen_at"]) if row["last_seen_at"] else None,
            )
            for row in rows
        ]

    def rotate_device_secret(self, device_id: str) -> tuple[str, int]:
        row = self._device_row(device_id)
        if not row:
            raise ValueError("unknown device")
        version = int(row["secret_version"]) + 1
        salt = generate_salt()
        with self._connect() as connection:
            connection.execute(
                "UPDATE devices SET secret_salt = ?, secret_version = ?, revoked = 0 WHERE device_id = ?",
                (salt, version, device_id),
            )
        return derive_device_secret(self.master_key, device_id, salt, version), version

    def set_revoked(self, device_id: str, revoked: bool) -> None:
        with self._connect() as connection:
            cursor = connection.execute("UPDATE devices SET revoked = ? WHERE device_id = ?", (int(revoked), device_id))
        if cursor.rowcount != 1:
            raise ValueError("unknown device")

    def consume_nonce(self, device_id: str, nonce: str, *, retention_seconds: int = 300) -> bool:
        cutoff = (_utcnow() - timedelta(seconds=retention_seconds)).isoformat()
        try:
            with self._connect() as connection:
                connection.execute("DELETE FROM device_nonces WHERE used_at < ?", (cutoff,))
                connection.execute(
                    "INSERT INTO device_nonces(device_id, nonce, used_at) VALUES (?, ?, ?)",
                    (device_id, nonce, _utcnow().isoformat()),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def create_task(
        self,
        device_id: str,
        action: ActionId,
        parameters: dict[str, Any],
        requires_consent: bool,
        ttl_seconds: int,
    ) -> TaskView:
        if self.get_device_secret(device_id) is None:
            raise ValueError("unknown or revoked device")
        created_at = _utcnow()
        expires_at = created_at + timedelta(seconds=ttl_seconds)
        task_id = f"task-{uuid4().hex}"
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO tasks(task_id, device_id, action, parameters_json, requires_consent, status, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id,
                    device_id,
                    action.value,
                    json.dumps(parameters, separators=(",", ":")),
                    int(requires_consent),
                    TaskStatus.QUEUED.value,
                    created_at.isoformat(),
                    expires_at.isoformat(),
                ),
            )
        return self.get_task(task_id)

    def list_tasks(self, *, device_id: str | None = None, limit: int = 100) -> list[TaskView]:
        query = "SELECT task_id FROM tasks"
        args: list[Any] = []
        if device_id:
            query += " WHERE device_id = ?"
            args.append(device_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        with self._connect() as connection:
            rows = connection.execute(query, args).fetchall()
        return [self.get_task(row["task_id"]) for row in rows]

    def claim_next_task(self, device_id: str) -> TaskView | None:
        if self.get_device_secret(device_id) is None:
            raise ValueError("unknown or revoked device")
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
        return self.get_task(row["task_id"])

    def save_result(self, task_id: str, device_id: str, submission: TaskResultSubmission) -> None:
        with self._connect() as connection:
            task = connection.execute("SELECT device_id, status FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if task is None or task["device_id"] != device_id:
                raise ValueError("task does not belong to device")
            if task["status"] not in {TaskStatus.DELIVERED.value, TaskStatus.CONSENT_REQUIRED.value}:
                raise ValueError("task is not accepting a result")
            connection.execute(
                "INSERT OR REPLACE INTO results(task_id, status, output_json, error, completed_at) VALUES (?, ?, ?, ?, ?)",
                (
                    task_id,
                    submission.status.value,
                    json.dumps(submission.output, separators=(",", ":")),
                    submission.error,
                    submission.completed_at.isoformat(),
                ),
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
            task_id=row["task_id"],
            device_id=row["device_id"],
            action=ActionId(row["action"]),
            parameters=json.loads(row["parameters_json"]),
            requires_consent=bool(row["requires_consent"]),
            status=TaskStatus(row["status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
            delivered_at=datetime.fromisoformat(row["delivered_at"]) if row["delivered_at"] else None,
            result=result,
        )

    def create_ticket(self, device_id: str, payload: CreateTicketRequest) -> TicketView:
        if self.get_device_secret(device_id) is None:
            raise ValueError("unknown or revoked device")
        now = _utcnow()
        ticket_id = f"ticket-{uuid4().hex[:12]}"
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO tickets(
                    ticket_id, device_id, user_request, severity, status, stop_reason, user_message, it_summary,
                    diagnostics_json, attempted_actions_json, error_log_json, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ticket_id,
                    device_id,
                    payload.user_request,
                    payload.severity.value,
                    TicketStatus.OPEN.value,
                    payload.stop_reason,
                    payload.user_message,
                    payload.it_summary,
                    json.dumps(payload.diagnostics, separators=(",", ":")),
                    json.dumps(payload.attempted_actions, separators=(",", ":")),
                    json.dumps(payload.error_log, separators=(",", ":")),
                    json.dumps(payload.metadata, separators=(",", ":")),
                    now.isoformat(),
                    now.isoformat(),
                ),
            )
        return self.get_ticket(ticket_id)

    def get_ticket(self, ticket_id: str) -> TicketView:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise ValueError("ticket not found")
        return TicketView(
            ticket_id=row["ticket_id"],
            device_id=row["device_id"],
            user_request=row["user_request"],
            severity=TicketSeverity(row["severity"]),
            status=TicketStatus(row["status"]),
            stop_reason=row["stop_reason"],
            user_message=row["user_message"],
            it_summary=row["it_summary"],
            diagnostics=json.loads(row["diagnostics_json"]),
            attempted_actions=json.loads(row["attempted_actions_json"]),
            error_log=json.loads(row["error_log_json"]),
            metadata=json.loads(row["metadata_json"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            forwarded_at=datetime.fromisoformat(row["forwarded_at"]) if row["forwarded_at"] else None,
            forward_error=row["forward_error"],
        )

    def list_tickets(
        self,
        *,
        device_id: str | None = None,
        status: TicketStatus | None = None,
        limit: int = 100,
    ) -> list[TicketView]:
        clauses: list[str] = []
        args: list[Any] = []
        if device_id:
            clauses.append("device_id = ?")
            args.append(device_id)
        if status:
            clauses.append("status = ?")
            args.append(status.value)
        query = "SELECT ticket_id FROM tickets"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC LIMIT ?"
        args.append(limit)
        with self._connect() as connection:
            rows = connection.execute(query, args).fetchall()
        return [self.get_ticket(row["ticket_id"]) for row in rows]

    def set_ticket_status(self, ticket_id: str, status: TicketStatus) -> TicketView:
        now = _utcnow().isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status.value, now, ticket_id),
            )
        if cursor.rowcount != 1:
            raise ValueError("ticket not found")
        return self.get_ticket(ticket_id)

    def record_ticket_forwarding(self, ticket_id: str, *, forwarded: bool, error: str | None) -> TicketView:
        now = _utcnow()
        status = TicketStatus.FORWARDED.value if forwarded else TicketStatus.OPEN.value
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE tickets SET status = ?, forwarded_at = ?, forward_error = ?, updated_at = ? WHERE ticket_id = ?",
                (
                    status,
                    now.isoformat() if forwarded else None,
                    error,
                    now.isoformat(),
                    ticket_id,
                ),
            )
        if cursor.rowcount != 1:
            raise ValueError("ticket not found")
        return self.get_ticket(ticket_id)
