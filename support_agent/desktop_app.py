from __future__ import annotations

import argparse
import sys
import threading

from .control.endpoint import EndpointSettings
from .guides import build_teaching_plan, resolve_asset
from .user_portal import UserPortalState

try:
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont
    from PySide6.QtSvgWidgets import QSvgWidget
    from PySide6.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QMessageBox,
        QPushButton,
        QScrollArea,
        QStackedWidget,
        QTableWidget,
        QTableWidgetItem,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover - packaging/runtime guard
    raise SystemExit(
        "The desktop UI requires PySide6. Install with: python -m pip install -e ."
    ) from exc


APP_STYLE = """
QWidget { background: #08111f; color: #e7eef8; font-family: 'Segoe UI'; font-size: 14px; }
QMainWindow { background: #08111f; }
QFrame#Sidebar { background: #0b1626; border-right: 1px solid #1f3551; }
QFrame#Card { background: #0f1c2e; border: 1px solid #223a59; border-radius: 16px; }
QLabel#Title { font-size: 30px; font-weight: 700; }
QLabel#SectionTitle { font-size: 20px; font-weight: 650; }
QLabel#Muted { color: #91a4bd; }
QLabel#Badge { background: #142842; border: 1px solid #2a527c; border-radius: 12px; padding: 6px 10px; }
QLabel#Success { background: #0d3327; border: 1px solid #176047; border-radius: 10px; padding: 10px; }
QLabel#Warning { background: #3a2c0b; border: 1px solid #8a6815; border-radius: 10px; padding: 10px; }
QLabel#Error { background: #3b1118; border: 1px solid #7f1d1d; border-radius: 10px; padding: 10px; }
QPushButton { background: #2563eb; border: none; border-radius: 10px; padding: 10px 14px; font-weight: 650; }
QPushButton:hover { background: #3274f0; }
QPushButton:disabled { background: #26364c; color: #76879d; }
QPushButton#Secondary { background: #26364c; }
QPushButton#Danger { background: #9f1d2f; }
QPushButton#Nav { background: transparent; text-align: left; padding: 12px 16px; }
QPushButton#Nav:hover { background: #12243b; }
QTextEdit { background: #0a1423; border: 1px solid #2a405f; border-radius: 12px; padding: 10px; }
QTableWidget { background: #0a1423; border: 1px solid #2a405f; gridline-color: #20354f; border-radius: 10px; }
QHeaderView::section { background: #13243a; color: #e7eef8; padding: 8px; border: none; }
QScrollArea { border: none; }
"""


def _section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("SectionTitle")
    return label


class SupportAgentWindow(QMainWindow):
    def __init__(self, settings: EndpointSettings | None) -> None:
        super().__init__()
        self.state = UserPortalState(settings, start_background=settings is not None)
        self.state.start()
        self.setWindowTitle("Support-Agent")
        self.resize(1180, 760)
        self.setMinimumSize(980, 660)
        self._busy = False
        self._last_signature: tuple | None = None

        self.pages = QStackedWidget()
        self.issue_input = QTextEdit()
        self.issue_input.setPlaceholderText("Describe what is not working in your own words…")
        self.issue_input.setFixedHeight(120)
        self.solve_button = QPushButton("Solve my issue")
        self.solve_button.clicked.connect(self._solve)

        self.approve_button = QPushButton("Approve recommended fix")
        self.approve_button.clicked.connect(self._approve_fix)
        self.decline_button = QPushButton("Decline")
        self.decline_button.setObjectName("Danger")
        self.decline_button.clicked.connect(self._decline_fix)
        self.approve_button.hide()
        self.decline_button.hide()

        self.server_task_label = QLabel("")
        self.server_task_label.setWordWrap(True)
        self.server_task_label.setObjectName("Warning")
        self.server_task_label.hide()
        self.server_approve_button = QPushButton("Approve IT-requested action")
        self.server_approve_button.clicked.connect(self._approve_server_task)
        self.server_decline_button = QPushButton("Decline IT action")
        self.server_decline_button.setObjectName("Danger")
        self.server_decline_button.clicked.connect(self._decline_server_task)
        self.server_approve_button.hide()
        self.server_decline_button.hide()

        self.status_label = QLabel("Ready. Describe the issue and let Support-Agent collect evidence.")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("Muted")
        self.guide_container = QVBoxLayout()
        self.evidence_table = QTableWidget(0, 3)
        self.evidence_table.setHorizontalHeaderLabels(["Check", "Status", "Evidence"])
        self.evidence_table.horizontalHeader().setStretchLastSection(True)
        self.ticket_id = QLabel("No ticket created")
        self.ticket_id.setObjectName("Muted")
        self.ticket_status = QLabel("")
        self.stop_reason = QLabel("")
        self.stop_reason.setWordWrap(True)
        self.it_summary = QTextEdit()
        self.it_summary.setReadOnly(True)
        self.error_log = QTextEdit()
        self.error_log.setReadOnly(True)
        self.connection_label = QLabel()
        self.connection_label.setWordWrap(True)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(root)

        self.pages.addWidget(self._build_support_page())
        self.pages.addWidget(self._build_evidence_page())
        self.pages.addWidget(self._build_ticket_page())
        self.pages.addWidget(self._build_settings_page())

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(900)
        self._refresh(force=True)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.state.stop()
        super().closeEvent(event)

    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(220)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(18, 24, 18, 20)
        title = QLabel("Support-Agent")
        title.setObjectName("SectionTitle")
        subtitle = QLabel("Self-service IT support")
        subtitle.setObjectName("Muted")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(22)
        for index, label in enumerate(("Support", "Evidence", "Ticket", "Connection")):
            button = QPushButton(label)
            button.setObjectName("Nav")
            button.clicked.connect(lambda _checked=False, i=index: self.pages.setCurrentIndex(i))
            layout.addWidget(button)
        layout.addStretch(1)
        policy = QLabel("Restricted diagnostics\nAllowlisted repairs only")
        policy.setObjectName("Muted")
        layout.addWidget(policy)
        return side

    def _page_shell(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(30, 26, 30, 30)
        heading = QLabel(title)
        heading.setObjectName("Title")
        caption = QLabel(subtitle)
        caption.setObjectName("Muted")
        caption.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(caption)
        layout.addSpacing(14)
        return page, layout

    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("Card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        return frame, layout

    def _build_support_page(self) -> QWidget:
        page, layout = self._page_shell(
            "How can I help?",
            "Describe the problem. Support-Agent will collect restricted evidence, try only approved fixes, and create a clear ticket when it must stop.",
        )
        card, card_layout = self._card()
        card_layout.addWidget(_section_label("What is not working?"))
        card_layout.addWidget(self.issue_input)
        actions = QHBoxLayout()
        actions.addWidget(self.solve_button)
        actions.addWidget(self.approve_button)
        actions.addWidget(self.decline_button)
        actions.addStretch(1)
        card_layout.addLayout(actions)
        card_layout.addWidget(self.status_label)
        card_layout.addWidget(self.server_task_label)
        server_actions = QHBoxLayout()
        server_actions.addWidget(self.server_approve_button)
        server_actions.addWidget(self.server_decline_button)
        server_actions.addStretch(1)
        card_layout.addLayout(server_actions)
        layout.addWidget(card)

        guide_card, guide_layout = self._card()
        guide_layout.addWidget(_section_label("Verified repair guidance"))
        guide_host = QWidget()
        self.guide_container = QVBoxLayout(guide_host)
        self.guide_container.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(guide_host)
        scroll.setMinimumHeight(280)
        guide_layout.addWidget(scroll)
        layout.addWidget(guide_card, 1)
        return page

    def _build_evidence_page(self) -> QWidget:
        page, layout = self._page_shell(
            "Evidence",
            "Only verified diagnostic facts appear here. Passing checks are not treated as proof that an unrelated user problem is solved.",
        )
        card, card_layout = self._card()
        card_layout.addWidget(self.evidence_table)
        layout.addWidget(card, 1)
        return page

    def _build_ticket_page(self) -> QWidget:
        page, layout = self._page_shell(
            "Escalation ticket",
            "When self-service reaches a policy or verification boundary, Support-Agent prepares the technical handoff automatically.",
        )
        top, top_layout = self._card()
        top_layout.addWidget(self.ticket_id)
        top_layout.addWidget(self.ticket_status)
        top_layout.addWidget(_section_label("Why automation stopped"))
        top_layout.addWidget(self.stop_reason)
        layout.addWidget(top)

        summary, summary_layout = self._card()
        summary_layout.addWidget(_section_label("IT-facing summary"))
        summary_layout.addWidget(self.it_summary)
        summary_layout.addWidget(_section_label("Bounded error log"))
        summary_layout.addWidget(self.error_log)
        layout.addWidget(summary, 1)
        return page

    def _build_settings_page(self) -> QWidget:
        page, layout = self._page_shell(
            "Connection & privacy",
            "The desktop app can work standalone or connect to the central control server through the existing signed endpoint channel.",
        )
        card, card_layout = self._card()
        card_layout.addWidget(self.connection_label)
        policy = QLabel(
            "Security boundary\n\n"
            "• No arbitrary shell or PowerShell\n"
            "• No remote desktop or unrestricted file browser\n"
            "• Repairs use fixed action IDs\n"
            "• Consent is required for supported state-changing actions\n"
            "• Failed or unsupported repairs are escalated with evidence"
        )
        policy.setWordWrap(True)
        card_layout.addWidget(policy)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _run_async(self, function) -> None:
        if self._busy:
            return
        self._busy = True
        self.solve_button.setDisabled(True)
        self.status_label.setText("Working… collecting and validating evidence.")

        def runner() -> None:
            try:
                function()
            except Exception as exc:
                with self.state.lock:
                    self.state.last_error = f"Desktop operation failed: {type(exc).__name__}: {exc}"
            finally:
                self._busy = False

        threading.Thread(target=runner, daemon=True).start()

    def _solve(self) -> None:
        text = self.issue_input.toPlainText().strip()
        if not text:
            QMessageBox.information(self, "Support-Agent", "Describe the problem first.")
            return
        self._run_async(lambda: self.state.solve(text))

    def _approve_fix(self) -> None:
        answer = QMessageBox.question(
            self,
            "Approve repair",
            "Run the verified low-risk repair and automatically re-test afterward?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run_async(self.state.approve_recommended_fix)

    def _decline_fix(self) -> None:
        self.state.decline_recommended_fix()
        self._refresh(force=True)

    def _approve_server_task(self) -> None:
        snap = self.state.snapshot()
        task = snap.get("pending_server_task")
        if task is None:
            return
        answer = QMessageBox.question(
            self,
            "Approve IT-requested action",
            f"IT requested '{task.action.value}'. Allow this registered action to run?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run_async(self.state.approve_server_task)

    def _decline_server_task(self) -> None:
        self.state.decline_server_task()
        self._refresh(force=True)

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _refresh(self, force: bool = False) -> None:
        snap = self.state.snapshot()
        outcome = snap.get("solve_outcome")
        ticket = snap.get("last_ticket")
        pending = snap.get("pending_server_task")
        signature = (
            getattr(outcome, "status", None),
            getattr(outcome, "user_message", None),
            str(ticket),
            getattr(pending, "task_id", None),
            snap.get("last_error"),
            self._busy,
        )
        if not force and signature == self._last_signature:
            return
        self._last_signature = signature
        self.solve_button.setDisabled(self._busy)

        message = snap.get("last_activity") or "Ready."
        if snap.get("last_error"):
            message = f"{message}\n\nError: {snap['last_error']}"
            self.status_label.setObjectName("Error")
        elif outcome is not None and outcome.status == "resolved":
            self.status_label.setObjectName("Success")
        elif outcome is not None and outcome.status in {"needs_consent", "escalate"}:
            self.status_label.setObjectName("Warning")
        else:
            self.status_label.setObjectName("Muted")
        self.status_label.setText(message)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

        needs_consent = outcome is not None and outcome.status == "needs_consent"
        self.approve_button.setVisible(needs_consent)
        self.decline_button.setVisible(needs_consent)

        has_server_task = pending is not None
        self.server_task_label.setVisible(has_server_task)
        self.server_approve_button.setVisible(has_server_task)
        self.server_decline_button.setVisible(has_server_task)
        if pending is not None:
            self.server_task_label.setText(
                f"IT approval request: {pending.action.value}\nParameters: {pending.parameters}"
            )

        self._refresh_evidence(outcome)
        self._refresh_guide(outcome)
        self._refresh_ticket(ticket, outcome)
        connected = snap.get("connected")
        self.connection_label.setText(
            f"Mode: {'Connected endpoint' if connected else 'Standalone'}\n"
            f"Device: {snap.get('device_id') or 'standalone'}\n"
            f"Server: {snap.get('server_url') or 'not configured'}"
        )

    def _refresh_evidence(self, outcome) -> None:
        self.evidence_table.setRowCount(0)
        if outcome is None or outcome.report is None:
            return
        for result in outcome.report.diagnostics:
            row = self.evidence_table.rowCount()
            self.evidence_table.insertRow(row)
            self.evidence_table.setItem(row, 0, QTableWidgetItem(result.test))
            self.evidence_table.setItem(row, 1, QTableWidgetItem(result.status.value))
            self.evidence_table.setItem(row, 2, QTableWidgetItem(result.evidence))
        self.evidence_table.resizeColumnsToContents()

    def _refresh_guide(self, outcome) -> None:
        self._clear_layout(self.guide_container)
        if outcome is None or outcome.report is None:
            label = QLabel("No guide selected yet.")
            label.setObjectName("Muted")
            self.guide_container.addWidget(label)
            self.guide_container.addStretch(1)
            return
        plan = build_teaching_plan(outcome.report.diagnosis.code)
        if plan.guide is None:
            label = QLabel(plan.reason)
            label.setWordWrap(True)
            label.setObjectName("Warning")
            self.guide_container.addWidget(label)
            self.guide_container.addStretch(1)
            return
        guide = plan.guide
        title = QLabel(guide.title)
        title.setObjectName("SectionTitle")
        self.guide_container.addWidget(title)
        for index, step in enumerate(guide.steps, start=1):
            heading = QLabel(f"{index}. {step.title}")
            heading.setStyleSheet("font-weight: 650; font-size: 16px;")
            text = QLabel(step.instruction)
            text.setWordWrap(True)
            self.guide_container.addWidget(heading)
            self.guide_container.addWidget(text)
            if step.image_asset:
                svg = QSvgWidget(resolve_asset(step.image_asset))
                svg.setMinimumHeight(220)
                svg.setMaximumHeight(300)
                self.guide_container.addWidget(svg)
        if guide.video_url:
            video = QLabel(f"Approved video: {guide.video_url}")
        else:
            video = QLabel("No approved video is registered. Support-Agent will not invent one.")
        video.setObjectName("Muted")
        video.setWordWrap(True)
        self.guide_container.addWidget(video)
        self.guide_container.addStretch(1)

    def _refresh_ticket(self, ticket, outcome) -> None:
        if not ticket:
            self.ticket_id.setText("No ticket created")
            self.ticket_status.setText("")
            self.stop_reason.setText(getattr(outcome, "stop_reason", "") or "")
            self.it_summary.clear()
            self.error_log.clear()
            return
        if hasattr(ticket, "model_dump"):
            data = ticket.model_dump(mode="json")
        else:
            data = dict(ticket)
        self.ticket_id.setText(f"Ticket: {data.get('ticket_id', 'unknown')}")
        self.ticket_status.setText(f"Status: {data.get('status', 'unknown')}")
        self.stop_reason.setText(data.get("stop_reason") or getattr(outcome, "stop_reason", "") or "")
        self.it_summary.setPlainText(data.get("it_summary") or "")
        logs = data.get("error_log") or []
        self.error_log.setPlainText("\n".join(logs) if isinstance(logs, list) else str(logs))


def _load_settings(path: str | None) -> EndpointSettings | None:
    try:
        return EndpointSettings.load(path)
    except RuntimeError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the native Support-Agent desktop application.")
    parser.add_argument("--config", help="Endpoint configuration path")
    args = parser.parse_args()
    app = QApplication(sys.argv)
    app.setApplicationName("Support-Agent")
    app.setStyleSheet(APP_STYLE)
    app.setFont(QFont("Segoe UI", 10))
    window = SupportAgentWindow(_load_settings(args.config))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
