from __future__ import annotations

import argparse
import html
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from .control.endpoint import ControlClient, EndpointSettings, execute_task, validate_signed_task
from .control.models import ActionId, SignedTask, TaskResultSubmission, TaskStatus, TicketView
from .guides import GuideRepository, TeachingPlan, build_teaching_plan, resolve_asset
from .models import DiagnosisCode, SupportReport
from .solver import SolveOutcome, analyze_support_request, apply_recommended_fix
from .ticketing import make_ticket_request


class UserPortalState:
    def __init__(
        self,
        settings: EndpointSettings | None,
        *,
        client: ControlClient | None = None,
        executor: Callable[..., TaskResultSubmission] = execute_task,
        start_background: bool = True,
    ) -> None:
        self.settings = settings
        self.client = client or (ControlClient(settings) if settings else None)
        self.executor = executor
        self.start_background = start_background and self.client is not None
        self.csrf_token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.pending_server_task: SignedTask | None = None
        self.solve_outcome: SolveOutcome | None = None
        self.last_ticket: TicketView | dict | None = None
        self.last_error: str | None = None
        self.last_activity = "Describe the problem and press Solve my issue."

    def start(self) -> None:
        if not self.start_background or self.worker is not None:
            return
        self.worker = threading.Thread(target=self._poll_loop, name="support-agent-user-poller", daemon=True)
        self.worker.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.worker is not None:
            self.worker.join(timeout=2)

    def _poll_loop(self) -> None:
        assert self.client is not None
        interval = self.settings.poll_interval_seconds if self.settings else 5.0
        while not self.stop_event.is_set():
            try:
                with self.lock:
                    busy = self.pending_server_task is not None
                if not busy:
                    task = self.client.poll_task()
                    if task is not None:
                        self._handle_server_task(task)
            except Exception as exc:
                with self.lock:
                    self.last_error = f"Server connection error: {type(exc).__name__}: {exc}"
            self.stop_event.wait(interval)

    def _handle_server_task(self, task: SignedTask) -> None:
        if self.settings is None or self.client is None:
            return
        validate_signed_task(task, self.settings)
        if task.requires_consent:
            with self.lock:
                self.pending_server_task = task
                self.last_activity = f"IT requested approval for {task.action.value}."
                self.last_error = None
            return
        result = self.executor(task, self.settings, interactive=False)
        self.client.submit_result(task.task_id, result)
        with self.lock:
            self.last_activity = f"IT task {task.task_id} finished with {result.status.value}."
            self.last_error = result.error

    def solve(self, user_request: str) -> None:
        outcome = analyze_support_request(user_request)
        with self.lock:
            self.solve_outcome = outcome
            self.last_ticket = None
            self.last_error = None
            self.last_activity = outcome.user_message
        if outcome.status == "escalate":
            self._create_ticket(outcome)

    def approve_recommended_fix(self) -> None:
        with self.lock:
            outcome = self.solve_outcome
        if outcome is None or outcome.status != "needs_consent":
            raise RuntimeError("No self-service repair is waiting for approval.")
        updated = apply_recommended_fix(outcome)
        with self.lock:
            self.solve_outcome = updated
            self.last_activity = updated.user_message
            self.last_error = updated.error_log[-1] if updated.error_log else None
        if updated.status == "escalate":
            self._create_ticket(updated)

    def decline_recommended_fix(self) -> None:
        with self.lock:
            outcome = self.solve_outcome
            if outcome is None or outcome.status != "needs_consent":
                raise RuntimeError("No self-service repair is waiting for approval.")
            self.solve_outcome = outcome.model_copy(
                update={
                    "status": "failed",
                    "stop_reason": "The user declined the recommended repair permission.",
                    "user_message": "I stopped because you declined the repair. No system change was made and no ticket was sent.",
                }
            )
            self.last_activity = self.solve_outcome.user_message

    def approve_server_task(self) -> None:
        if self.settings is None or self.client is None:
            raise RuntimeError("This device is not connected to a control server.")
        with self.lock:
            task = self.pending_server_task
        if task is None:
            raise RuntimeError("No IT task is waiting for approval.")
        result = self.executor(task, self.settings, interactive=True, consent_prompt=lambda _: True)
        self.client.submit_result(task.task_id, result)
        with self.lock:
            self.pending_server_task = None
            self.last_activity = f"IT task {task.task_id} finished with {result.status.value}."
            self.last_error = result.error

    def decline_server_task(self) -> None:
        if self.client is None:
            raise RuntimeError("This device is not connected to a control server.")
        with self.lock:
            task = self.pending_server_task
        if task is None:
            raise RuntimeError("No IT task is waiting for approval.")
        result = TaskResultSubmission(status=TaskStatus.DECLINED, error="User declined the action in the local portal.")
        self.client.submit_result(task.task_id, result)
        with self.lock:
            self.pending_server_task = None
            self.last_activity = "The IT-requested action was declined."

    def _create_ticket(self, outcome: SolveOutcome) -> None:
        stop_reason = outcome.stop_reason or "Self-service could not proceed safely."
        payload = make_ticket_request(
            user_request=outcome.user_request,
            stop_reason=stop_reason,
            user_message=outcome.user_message,
            report=outcome.report,
            attempted_actions=outcome.attempted_actions,
            error_log=outcome.error_log,
            metadata={"source": "user_portal", "automatic": True},
        )
        if self.client is not None:
            try:
                ticket = self.client.submit_ticket(payload)
            except Exception as exc:
                fallback = self._save_local_ticket(payload.model_dump(mode="json"), forwarding_error=str(exc))
                with self.lock:
                    self.last_ticket = fallback
                    self.last_error = f"Ticket forwarding failed: {type(exc).__name__}: {exc}"
                    self.last_activity = "The ticket was saved locally because the control server could not accept it."
                return
            with self.lock:
                self.last_ticket = ticket
                self.last_activity = f"Ticket {ticket.ticket_id} created automatically."
                if ticket.forward_error:
                    self.last_error = f"Ticket created, but email forwarding did not complete: {ticket.forward_error}"
            return

        fallback = self._save_local_ticket(payload.model_dump(mode="json"))
        with self.lock:
            self.last_ticket = fallback
            self.last_activity = "The ticket was saved locally. Connect this device to the control server to forward tickets automatically."

    def _save_local_ticket(self, payload: dict, *, forwarding_error: str | None = None) -> dict:
        directory = Path.home() / ".support-agent" / "tickets"
        directory.mkdir(parents=True, exist_ok=True)
        ticket_id = f"local-{uuid4().hex[:12]}"
        ticket = {
            "ticket_id": ticket_id,
            "device_id": self.settings.device_id if self.settings else "standalone",
            "status": "local_only",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "forward_error": forwarding_error,
            **payload,
        }
        path = directory / f"{ticket_id}.json"
        path.write_text(json.dumps(ticket, indent=2), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        ticket["local_path"] = str(path)
        return ticket

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "connected": self.settings is not None,
                "device_id": self.settings.device_id if self.settings else None,
                "server_url": self.settings.server_url if self.settings else None,
                "pending_server_task": self.pending_server_task.model_copy(deep=True) if self.pending_server_task else None,
                "solve_outcome": self.solve_outcome.model_copy(deep=True) if self.solve_outcome else None,
                "last_ticket": self.last_ticket.model_copy(deep=True) if isinstance(self.last_ticket, TicketView) else self.last_ticket,
                "last_error": self.last_error,
                "last_activity": self.last_activity,
            }


def _teaching_plan(outcome: SolveOutcome | None) -> TeachingPlan | None:
    if outcome is None or outcome.report is None:
        return None
    return build_teaching_plan(outcome.report.diagnosis.code)


def create_user_app(
    settings: EndpointSettings | None = None,
    *,
    client: ControlClient | None = None,
    executor: Callable[..., TaskResultSubmission] = execute_task,
    start_background: bool = True,
) -> FastAPI:
    state = UserPortalState(settings, client=client, executor=executor, start_background=start_background)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        state.start()
        try:
            yield
        finally:
            state.stop()

    app = FastAPI(title="Support-Agent User Portal", version="0.6.0", lifespan=lifespan)
    app.state.portal = state

    def verify_csrf(token: str) -> None:
        if not secrets.compare_digest(token, state.csrf_token):
            raise HTTPException(403, "invalid form token")

    @app.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        return HTMLResponse(_render_home(state))

    @app.post("/solve")
    async def solve(request: Request, csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        body = (await request.body()).decode("utf-8", errors="replace")
        fields = urllib.parse.parse_qs(body, keep_blank_values=True)
        user_request = fields.get("request", [""])[0][:2000]
        state.solve(user_request)
        return RedirectResponse("/", status_code=303)

    @app.post("/approve-fix")
    def approve_fix(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        try:
            state.approve_recommended_fix()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return RedirectResponse("/", status_code=303)

    @app.post("/decline-fix")
    def decline_fix(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        try:
            state.decline_recommended_fix()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return RedirectResponse("/", status_code=303)

    @app.post("/approve-it-task")
    def approve_it_task(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        try:
            state.approve_server_task()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return RedirectResponse("/", status_code=303)

    @app.post("/decline-it-task")
    def decline_it_task(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        try:
            state.decline_server_task()
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return RedirectResponse("/", status_code=303)

    @app.get("/guide-image/{guide_id}/{step_number}")
    def guide_image(guide_id: str, step_number: int) -> FileResponse:
        guide = next((item for item in GuideRepository().load() if item.id == guide_id), None)
        if guide is None or step_number < 1 or step_number > len(guide.steps):
            raise HTTPException(404, "guide image not found")
        asset = guide.steps[step_number - 1].image_asset
        if not asset:
            raise HTTPException(404, "guide step has no image")
        return FileResponse(resolve_asset(asset), media_type="image/svg+xml")

    @app.get("/api/status")
    def api_status() -> JSONResponse:
        snapshot = state.snapshot()
        ticket = snapshot["last_ticket"]
        ticket_id = ticket.ticket_id if isinstance(ticket, TicketView) else (ticket or {}).get("ticket_id")
        return JSONResponse(
            {
                "connected": snapshot["connected"],
                "device_id": snapshot["device_id"],
                "solve_status": snapshot["solve_outcome"].status if snapshot["solve_outcome"] else None,
                "ticket_id": ticket_id,
                "last_activity": snapshot["last_activity"],
                "last_error": snapshot["last_error"],
            }
        )

    return app


def _render_home(state: UserPortalState) -> str:
    snapshot = state.snapshot()
    outcome = snapshot["solve_outcome"]
    plan = _teaching_plan(outcome)
    ticket = snapshot["last_ticket"]
    connected_label = f"Connected as {html.escape(snapshot['device_id'])}" if snapshot["connected"] else "Standalone mode"
    refresh = '<meta http-equiv="refresh" content="5">' if snapshot["connected"] else ""
    error_html = f'<div class="alert error">{html.escape(snapshot["last_error"])}</div>' if snapshot["last_error"] else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{refresh}
<title>Support-Agent</title><style>
:root{{color-scheme:dark;font-family:Inter,system-ui,sans-serif}}body{{margin:0;background:#08111f;color:#e6edf7}}main{{max-width:1050px;margin:auto;padding:28px 18px 60px}}header{{display:flex;justify-content:space-between;gap:18px;align-items:center;margin-bottom:22px}}h1{{margin:0;font-size:clamp(2rem,5vw,3.5rem)}}.sub,.muted,small{{color:#9fb0c8}}.badge{{background:#13243d;border:1px solid #29476f;padding:9px 13px;border-radius:999px}}.card{{background:#0e1a2b;border:1px solid #223652;border-radius:18px;padding:20px;margin-top:16px}}textarea{{width:100%;min-height:110px;box-sizing:border-box;background:#091525;color:#e6edf7;border:1px solid #29476f;border-radius:12px;padding:12px;font:inherit}}button{{border:0;border-radius:12px;padding:12px 16px;font-weight:700;cursor:pointer;background:#3b82f6;color:white}}button.danger{{background:#b91c1c}}.actions{{display:flex;gap:10px;flex-wrap:wrap}}.alert{{border-radius:12px;padding:12px 14px;margin:12px 0}}.error{{background:#3b1118;border:1px solid #7f1d1d}}.warn{{background:#3a2c0b;border:1px solid #8a6815}}.ok{{background:#0d3327;border:1px solid #176047}}pre{{white-space:pre-wrap;word-break:break-word;background:#07101d;border:1px solid #20324b;border-radius:12px;padding:12px}}.guide-step img{{width:100%;border-radius:14px;border:1px solid #2a405f;background:white;margin-top:10px}}a{{color:#7db2ff}}
</style></head><body><main>
<header><div><h1>Support-Agent</h1><div class="sub">Tell me the problem. I will try only verified fixes and escalate clearly when I cannot.</div></div><div class="badge">{connected_label}</div></header>
{error_html}
<section class="card"><h2>What is not working?</h2><form method="post" action="/solve?csrf={state.csrf_token}"><textarea name="request" maxlength="2000" required placeholder="Example: Wi-Fi is connected but websites will not open"></textarea><p><button type="submit">Solve my issue</button></p></form><p class="muted">{html.escape(snapshot['last_activity'])}</p></section>
{_render_outcome(outcome, state.csrf_token)}
{_render_server_task(snapshot['pending_server_task'], state.csrf_token)}
{_render_ticket(ticket)}
{_render_guide(plan)}
</main></body></html>"""


def _render_outcome(outcome: SolveOutcome | None, csrf: str) -> str:
    if outcome is None:
        return ""
    report = outcome.report
    diagnostics = ""
    if report is not None:
        diagnostics = "".join(
            f'<li><strong>{html.escape(item.test)}</strong>: {html.escape(item.status.value)} — {html.escape(item.evidence)}</li>'
            for item in report.diagnostics
        )
    stop = f'<div class="alert warn"><strong>Why I stopped:</strong> {html.escape(outcome.stop_reason)}</div>' if outcome.stop_reason else ""
    errors = ""
    if outcome.error_log:
        errors = "<h3>Error log</h3><pre>" + html.escape("\n".join(outcome.error_log)) + "</pre>"
    actions = ""
    if outcome.attempted_actions:
        actions = "<h3>Attempted actions</h3><pre>" + html.escape(json.dumps(outcome.attempted_actions, indent=2)) + "</pre>"
    consent = ""
    if outcome.status == "needs_consent":
        consent = f'''<div class="alert warn">A verified low-risk repair is available, but it needs your permission.</div><div class="actions">
<form method="post" action="/approve-fix?csrf={csrf}"><button type="submit">Approve recommended fix</button></form>
<form method="post" action="/decline-fix?csrf={csrf}"><button class="danger" type="submit">Decline</button></form></div>'''
    cls = "ok" if outcome.status == "resolved" else "warn"
    return f'''<section class="card"><h2>Self-service result</h2><div class="alert {cls}">{html.escape(outcome.user_message)}</div>{stop}{consent}
<h3>Verified diagnostics</h3><ul>{diagnostics or '<li>No completed diagnostics.</li>'}</ul>{actions}{errors}</section>'''


def _render_server_task(task: SignedTask | None, csrf: str) -> str:
    if task is None:
        return ""
    return f'''<section class="card"><h2>IT approval request</h2><div class="alert warn">IT requested <strong>{html.escape(task.action.value)}</strong>. It will not run without your approval.</div>
<pre>{html.escape(json.dumps(task.parameters, indent=2))}</pre><div class="actions">
<form method="post" action="/approve-it-task?csrf={csrf}"><button type="submit">Approve IT action</button></form>
<form method="post" action="/decline-it-task?csrf={csrf}"><button class="danger" type="submit">Decline</button></form></div></section>'''


def _render_ticket(ticket: TicketView | dict | None) -> str:
    if ticket is None:
        return ""
    data = ticket.model_dump(mode="json") if isinstance(ticket, TicketView) else ticket
    error_log = data.get("error_log") or []
    forward = data.get("forward_error")
    forwarding = "Forwarded to IT." if data.get("status") == "forwarded" else (f"Forwarding note: {forward}" if forward else "Saved locally; not yet forwarded.")
    return f'''<section class="card"><h2>Support ticket</h2><div class="alert warn"><strong>{html.escape(str(data.get('ticket_id')))}</strong> — {html.escape(forwarding)}</div>
<h3>Why self-service could not continue</h3><p>{html.escape(str(data.get('stop_reason', 'Unknown')))}</p>
<h3>Clear IT summary</h3><pre>{html.escape(str(data.get('it_summary', '')))}</pre>
<h3>Attached error log</h3><pre>{html.escape(chr(10).join(str(x) for x in error_log) if error_log else 'No error lines recorded.')}</pre></section>'''


def _render_guide(plan: TeachingPlan | None) -> str:
    if plan is None or plan.guide is None:
        return ""
    guide = plan.guide
    steps = []
    for index, step in enumerate(guide.steps, start=1):
        image = f'<img src="/guide-image/{html.escape(guide.id)}/{index}" alt="{html.escape(step.title)}">' if step.image_asset else ""
        steps.append(f'<div class="guide-step"><h3>{index}. {html.escape(step.title)}</h3><p>{html.escape(step.instruction)}</p>{image}</div>')
    video = f'<p><a href="{html.escape(guide.video_url)}" target="_blank" rel="noopener noreferrer">Open approved video</a></p>' if guide.video_url else '<p class="muted">No approved video is registered; Support-Agent will not invent one.</p>'
    return f'''<section class="card"><h2>Verified repair guide</h2><p class="muted">{html.escape(guide.title)} · {html.escape(guide.source_name)}</p>{''.join(steps)}{video}</section>'''


def _load_optional_settings(config: str | None) -> EndpointSettings | None:
    try:
        return EndpointSettings.load(config)
    except RuntimeError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Support-Agent self-service user portal.")
    parser.add_argument("--config", help="Endpoint configuration path")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    settings = _load_optional_settings(args.config)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Support-Agent user portal: {url}")
    if settings is None:
        print("No endpoint registration found; unresolved tickets will be saved locally.")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_user_app(settings), host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
