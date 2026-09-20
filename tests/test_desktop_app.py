from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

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


def test_desktop_does_not_expose_endpoint_secret() -> None:
    from support_agent.control.endpoint import EndpointSettings

    qt = app()
    settings = EndpointSettings(
        server_url="http://127.0.0.1:8765",
        device_id="test-device",
        device_secret="must-never-render",
        allow_http=True,
    )
    window = SupportAgentWindow(settings)
    try:
        rendered = window.connection_label.text()
        assert "test-device" in rendered
        assert "must-never-render" not in rendered
    finally:
        window.close()
        qt.processEvents()
