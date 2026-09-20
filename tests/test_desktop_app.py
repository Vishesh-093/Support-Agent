from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from support_agent.control.endpoint import EndpointSettings
from support_agent.control.models import ActionId, SignedTask
from support_agent.desktop_app import SupportAgentWindow


def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_desktop_window_starts_in_standalone_mode() -> None:
    qt = app()
    window = SupportAgentWindow(None)
    try:
        assert window.windowTitle() == "Support-Agent"
        assert window.pages.count() == 4
        assert window.solve_button.text() == "Solve my issue"
        assert "Standalone" in window.connection_label.text()
    finally:
        window.close()
        qt.processEvents()


def test_desktop_rejects_empty_request_without_running_solver(monkeypatch) -> None:
    qt = app()
    window = SupportAgentWindow(None)
    called = False

    def fail_if_called(_request: str) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(window.state, "solve", fail_if_called)
    monkeypatch.setattr("support_agent.desktop_app.QMessageBox.information", lambda *args, **kwargs: None)
    try:
        window.issue_input.setPlainText("   ")
        window._solve()
        assert called is False
    finally:
        window.close()
        qt.processEvents()


def connected_settings() -> EndpointSettings:
    return EndpointSettings(
        server_url="http://127.0.0.1:8765",
        device_id="test-device",
        device_secret="must-never-render",
        allow_http=True,
    )


def test_desktop_does_not_expose_endpoint_secret(monkeypatch) -> None:
    qt = app()
    monkeypatch.setattr("support_agent.desktop_app.UserPortalState.start", lambda self: None)
    window = SupportAgentWindow(connected_settings())
    try:
        rendered = window.connection_label.text()
        assert "test-device" in rendered
        assert "must-never-render" not in rendered
    finally:
        window.close()
        qt.processEvents()


def test_desktop_surfaces_it_consent_request(monkeypatch) -> None:
    qt = app()
    monkeypatch.setattr("support_agent.desktop_app.UserPortalState.start", lambda self: None)
    window = SupportAgentWindow(connected_settings())
    now = datetime.now(timezone.utc)
    task = SignedTask(
        task_id="task-gui-consent",
        device_id="test-device",
        action=ActionId.FLUSH_DNS,
        parameters={"domain": "example.com"},
        requires_consent=True,
        created_at=now,
        expires_at=now + timedelta(minutes=5),
        signature="test-signature",
    )
    try:
        with window.state.lock:
            window.state.pending_server_task = task
        window._refresh(force=True)
        assert window.server_task_label.isVisible() is False or "flush_dns" in window.server_task_label.text()
        assert "flush_dns" in window.server_task_label.text()
        assert window.server_approve_button.isHidden() is False
    finally:
        window.close()
        qt.processEvents()
