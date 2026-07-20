from __future__ import annotations

import argparse
import html
import json
import secrets
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from .agent import SupportAgent
from .control.endpoint import ControlClient, EndpointSettings, execute_task, validate_signed_task
from .control.models import ActionId, SignedTask, TaskResultSubmission, TaskStatus
from .guides import GuideRepository, TeachingPlan, build_teaching_plan, resolve_asset
from .models import DiagnosisCode, SupportReport


class UserConsoleState:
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
        self.pending_task: SignedTask | None = None
        self.last_report: SupportReport | None = None
        self.last_submission: TaskResultSubmission | None = None
        self.last_task_id: str | None = None
        self.last_error: str | None = None
        self.last_activity: str = "Ready for local diagnosis."
        self.worker: threading.Thread | None = None
        self.pending_path = self._pending_path()
        self._load_pending_task()

    def _pending_path(self) -> Path | None:
        if self.settings is None:
            return None
        return Path.home() / ".support-agent" / "pending-consent.json"

    def _load_pending_task(self) -> None:
        path = self.pending_path
        if path is None or not path.is_file() or self.settings is None:
            return
        try:
            task = SignedTask.model_validate_json(path.read_text(encoding="utf-8"))
            validate_signed_task(task, self.settings)
        except Exception:
            path.unlink(missing_ok=True)
            return
        self.pending_task = task
        self.last_activity = f"Waiting for consent: {task.action.value}."

    def _save_pending_task(self) -> None:
        path = self.pending_path
        if path is None:
            return
        if self.pending_task is None:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.pending_task.model_dump_json(indent=2), encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass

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
                    has_pending = self.pending_task is not None
                if not has_pending:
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
                self.pending_task = task
                self.last_error = None
                self.last_activity = f"Consent requested for {task.action.value}."
                self._save_pending_task()
            return
        result = self.executor(task, self.settings, interactive=False)
        self.client.submit_result(task.task_id, result)
        self._record_result(task.task_id, result)

    def run_local_diagnosis(self) -> None:
        try:
            report = SupportAgent().run()
        except Exception as exc:
            with self.lock:
                self.last_error = f"Local diagnosis failed: {type(exc).__name__}: {exc}"
            return
        with self.lock:
            self.last_report = report
            self.last_submission = None
            self.last_task_id = None
            self.last_error = None
            self.last_activity = "Local diagnosis completed."

    def approve_pending(self) -> None:
        if self.settings is None or self.client is None:
            raise RuntimeError("This console is not connected to a control server.")
        with self.lock:
            task = self.pending_task
        if task is None:
            raise RuntimeError("There is no pending consent request.")
        result = self.executor(task, self.settings, interactive=True, consent_prompt=lambda _: True)
        self.client.submit_result(task.task_id, result)
        with self.lock:
            self.pending_task = None
            self._save_pending_task()
        self._record_result(task.task_id, result)

    def decline_pending(self) -> None:
        if self.client is None:
            raise RuntimeError("This console is not connected to a control server.")
        with self.lock:
            task = self.pending_task
        if task is None:
            raise RuntimeError("There is no pending consent request.")
        result = TaskResultSubmission(status=TaskStatus.DECLINED, error="User declined the action in the local console.")
        self.client.submit_result(task.task_id, result)
        with self.lock:
            self.pending_task = None
            self._save_pending_task()
        self._record_result(task.task_id, result)

    def _record_result(self, task_id: str, result: TaskResultSubmission) -> None:
        report = _report_from_output(result.output)
        with self.lock:
            self.last_submission = result
            self.last_report = report
            self.last_task_id = task_id
            self.last_error = result.error
            self.last_activity = f"Task {task_id} finished with status {result.status.value}."

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "connected": self.settings is not None,
                "device_id": self.settings.device_id if self.settings else None,
                "server_url": self.settings.server_url if self.settings else None,
                "pending_task": self.pending_task.model_copy(deep=True) if self.pending_task else None,
                "last_report": self.last_report.model_copy(deep=True) if self.last_report else None,
                "last_submission": self.last_submission.model_copy(deep=True) if self.last_submission else None,
                "last_task_id": self.last_task_id,
                "last_error": self.last_error,
                "last_activity": self.last_activity,
            }


def _report_from_output(output: dict) -> SupportReport | None:
    if not isinstance(output, dict):
        return None
    if "diagnostics" in output and "diagnosis" in output:
        try:
            return SupportReport.model_validate(output)
        except Exception:
            return None
    return None


def _teaching_plan(snapshot: dict) -> TeachingPlan | None:
    report = snapshot["last_report"]
    if report is not None:
        return build_teaching_plan(report.diagnosis.code)
    pending = snapshot["pending_task"]
    if pending is not None and pending.action == ActionId.FLUSH_DNS:
        return build_teaching_plan(DiagnosisCode.LIKELY_DNS_ISSUE)
    return None


def create_user_app(
    settings: EndpointSettings | None = None,
    *,
    client: ControlClient | None = None,
    executor: Callable[..., TaskResultSubmission] = execute_task,
    start_background: bool = True,
) -> FastAPI:
    state = UserConsoleState(settings, client=client, executor=executor, start_background=start_background)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        state.start()
        try:
            yield
        finally:
            state.stop()

    app = FastAPI(title="Support-Agent User Console", version="0.5.0", lifespan=lifespan)
    app.state.console = state

    def verify_csrf(token: str) -> None:
        if not secrets.compare_digest(token, state.csrf_token):
            raise HTTPException(status_code=403, detail="invalid form token")

    @app.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        return HTMLResponse(_render_home(state))

    @app.post("/diagnose")
    def diagnose(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        state.run_local_diagnosis()
        return RedirectResponse("/", status_code=303)

    @app.post("/approve")
    def approve(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        try:
            state.approve_pending()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return RedirectResponse("/", status_code=303)

    @app.post("/decline")
    def decline(csrf: str = Query(...)) -> RedirectResponse:
        verify_csrf(csrf)
        try:
            state.decline_pending()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return RedirectResponse("/", status_code=303)

    @app.get("/guide-image/{guide_id}/{step_number}")
    def guide_image(guide_id: str, step_number: int) -> FileResponse:
        guide = next((item for item in GuideRepository().load() if item.id == guide_id), None)
        if guide is None or step_number < 1 or step_number > len(guide.steps):
            raise HTTPException(status_code=404, detail="guide image not found")
        asset = guide.steps[step_number - 1].image_asset
        if not asset:
            raise HTTPException(status_code=404, detail="guide step has no image")
        return FileResponse(resolve_asset(asset), media_type="image/svg+xml")

    @app.get("/api/status")
    def api_status() -> JSONResponse:
        snapshot = state.snapshot()
        return JSONResponse(
            {
                "connected": snapshot["connected"],
                "device_id": snapshot["device_id"],
                "pending_action": snapshot["pending_task"].action.value if snapshot["pending_task"] else None,
                "last_activity": snapshot["last_activity"],
                "last_error": snapshot["last_error"],
            }
        )

    return app


def _render_home(state: UserConsoleState) -> str:
    snapshot = state.snapshot()
    plan = _teaching_plan(snapshot)
    connected_label = (
        f"Connected as {html.escape(snapshot['device_id'])}"
        if snapshot["connected"]
        else "Standalone local mode"
    )
    pending_html = _render_pending(snapshot["pending_task"], state.csrf_token)
    report_html = _render_report(snapshot["last_report"])
    guide_html = _render_guide(plan)
    error_html = f'<div class="alert error">{html.escape(snapshot["last_error"])}</div>' if snapshot["last_error"] else ""
    server_html = html.escape(snapshot["server_url"] or "No server configured")
    refresh = '<meta http-equiv="refresh" content="5">' if snapshot["connected"] else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{refresh}
<title>Support-Agent</title>
<style>
:root {{ color-scheme: dark; font-family: Inter, system-ui, sans-serif; }}
body {{ margin:0; background:#08111f; color:#e6edf7; }}
main {{ max-width:1100px; margin:auto; padding:28px 18px 60px; }}
header {{ display:flex; justify-content:space-between; gap:20px; align-items:center; margin-bottom:24px; }}
h1 {{ margin:0; font-size:clamp(2rem,5vw,3.5rem); }}
.sub {{ color:#9fb0c8; margin-top:8px; }}
.badge {{ background:#13243d; border:1px solid #29476f; padding:9px 13px; border-radius:999px; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(290px,1fr)); gap:16px; }}
.card {{ background:#0e1a2b; border:1px solid #223652; border-radius:18px; padding:20px; box-shadow:0 18px 55px rgba(0,0,0,.22); }}
.card h2,.card h3 {{ margin-top:0; }}
button {{ border:0; border-radius:12px; padding:12px 16px; font-weight:700; cursor:pointer; background:#3b82f6; color:white; }}
button.secondary {{ background:#334155; }} button.danger {{ background:#b91c1c; }}
.actions {{ display:flex; flex-wrap:wrap; gap:10px; }}
.alert {{ border-radius:12px; padding:12px 14px; margin:12px 0; }}
.error {{ background:#3b1118; border:1px solid #7f1d1d; }}
.warn {{ background:#3a2c0b; border:1px solid #8a6815; }}
.ok {{ background:#0d3327; border:1px solid #176047; }}
small,.muted {{ color:#9fb0c8; }}
.result {{ padding:10px 0; border-bottom:1px solid #20324b; }}
.result:last-child {{ border-bottom:0; }}
.guide-step {{ margin:18px 0 28px; }}
.guide-step img {{ width:100%; border-radius:14px; border:1px solid #2a405f; margin-top:12px; background:white; }}
a {{ color:#7db2ff; }} code {{ background:#14243a; padding:2px 6px; border-radius:6px; }}
</style>
</head>
<body><main>
<header><div><h1>Support-Agent</h1><div class="sub">Evidence-first PC help with restricted access</div></div><div class="badge">{connected_label}</div></header>
{error_html}
<div class="grid">
<section class="card"><h2>Device status</h2><p>{html.escape(snapshot['last_activity'])}</p><p class="muted">Control server: {server_html}</p>
<form method="post" action="/diagnose?csrf={state.csrf_token}"><button type="submit">Run local diagnosis</button></form></section>
{pending_html}
</div>
{report_html}
{guide_html}
</main></body></html>"""


def _render_pending(task: SignedTask | None, csrf: str) -> str:
    if task is None:
        return '<section class="card"><h2>Approval requests</h2><p class="muted">No action is waiting for your permission.</p></section>'
    action = html.escape(task.action.value)
    parameters = html.escape(json.dumps(task.parameters, indent=2))
    return f'''<section class="card"><h2>Approval required</h2>
<div class="alert warn">The server requested <strong>{action}</strong>. It will not run until you approve it.</div>
<pre>{parameters}</pre><div class="actions">
<form method="post" action="/approve?csrf={csrf}"><button type="submit">Approve this action</button></form>
<form method="post" action="/decline?csrf={csrf}"><button class="danger" type="submit">Decline</button></form>
</div></section>'''


def _render_report(report: SupportReport | None) -> str:
    if report is None:
        return '<section class="card" style="margin-top:16px"><h2>Latest diagnosis</h2><p class="muted">Run a diagnosis or wait for a server task.</p></section>'
    diagnostics = "".join(
        f'<div class="result"><strong>{html.escape(item.test)}</strong>: {html.escape(item.status.value)}<br><small>{html.escape(item.evidence)}</small></div>'
        for item in report.diagnostics
    )
    uncertainty = "".join(f"<li>{html.escape(item)}</li>" for item in report.diagnosis.uncertainty)
    return f'''<section class="card" style="margin-top:16px"><h2>Latest diagnosis</h2>
<div class="alert ok"><strong>{html.escape(report.diagnosis.code.value)}</strong> — confidence {report.diagnosis.confidence:.0%}</div>
{diagnostics}<h3>Recommended action</h3><p>{html.escape(report.diagnosis.recommended_action)}</p>
<h3>Uncertainty</h3><ul>{uncertainty or '<li>None recorded.</li>'}</ul></section>'''


def _render_guide(plan: TeachingPlan | None) -> str:
    if plan is None:
        return ""
    if plan.guide is None:
        return f'<section class="card" style="margin-top:16px"><h2>Verified repair guidance</h2><div class="alert warn">{html.escape(plan.reason)}</div><p>Escalate to IT with the diagnostic report.</p></section>'
    guide = plan.guide
    steps = []
    for index, step in enumerate(guide.steps, start=1):
        image = f'<img src="/guide-image/{html.escape(guide.id)}/{index}" alt="{html.escape(step.title)}">' if step.image_asset else ""
        steps.append(f'<div class="guide-step"><h3>{index}. {html.escape(step.title)}</h3><p>{html.escape(step.instruction)}</p>{image}</div>')
    video = (
        f'<p><a href="{html.escape(guide.video_url)}" target="_blank" rel="noopener noreferrer">Open approved video</a></p>'
        if guide.video_url
        else '<p class="muted">No approved video is registered. Support-Agent will not search for or invent one.</p>'
    )
    return f'''<section class="card" style="margin-top:16px"><h2>{html.escape(guide.title)}</h2>
<p class="muted">Verified {guide.reviewed_on.isoformat()} by {html.escape(guide.reviewed_by)} · Source: {html.escape(guide.source_name)}</p>
{''.join(steps)}{video}</section>'''


def _load_optional_settings(config: str | None) -> EndpointSettings | None:
    try:
        return EndpointSettings.load(config)
    except RuntimeError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local Support-Agent user console.")
    parser.add_argument("--config", help="Endpoint configuration path")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    settings = _load_optional_settings(args.config)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Support-Agent user console: {url}")
    if settings is None:
        print("No endpoint registration found; running in standalone local mode.")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_user_app(settings), host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
