# Support-Agent

Support-Agent is an evidence-first self-service IT support system. A user describes the problem in plain language, the endpoint runs restricted diagnostics, attempts only approved low-risk repairs with consent, verifies the result, and automatically creates a clear IT ticket when self-service cannot continue safely.

## Desktop user experience

The primary user interface is now a native Qt desktop application.

```text
User describes problem
        ↓
Restricted diagnostics
        ↓
Deterministic diagnosis
        ↓
Verified repair available?
  ├─ yes → ask permission → run allowlisted fix → verify again
  │          ├─ verified fixed → show success
  │          └─ not verified → create ticket automatically
  └─ no  → explain why automation stopped → create ticket automatically
```

The desktop app has four views:

- **Support** — plain-language request, status and verified repair guidance;
- **Evidence** — diagnostic facts separated from diagnosis;
- **Ticket** — ticket ID, stop reason, IT-facing summary and bounded error log;
- **Connection** — endpoint/server state and the current security boundary.

The older localhost browser portal remains available as a fallback/debug surface through `support-agent-web`.

## Security model

```text
AI/advisor -> verified evidence only
Administrator -> authenticated control API
Control server -> signed allowlisted tasks
Endpoint -> outbound HTTPS polling
Endpoint executor -> fixed action IDs only
Desktop GUI -> user request / evidence / consent / ticket display
```

The application has no arbitrary shell, PowerShell, remote desktop, unrestricted file browser, registry editor or unrestricted server-access function.

## Install for source testing

Python 3.12 or newer is required.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,build]"
$env:QT_QPA_PLATFORM="offscreen"
pytest
Remove-Item Env:QT_QPA_PLATFORM
support-agent-user
```

### Linux or macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,build]"
QT_QPA_PLATFORM=offscreen pytest
support-agent-user
```

`support-agent-user` and `support-agent-desktop` launch the native app.

## Build the Windows desktop package

From the repository root in PowerShell:

```powershell
.\scripts\build_windows.ps1
```

The build process runs tests, creates the native PyInstaller package, verifies the executable, creates a portable ZIP and writes a SHA-256 checksum.

Expected output:

```text
dist/
├── Support-Agent/
│   ├── Support-Agent.exe
│   └── runtime files...
├── Support-Agent-windows-x64.zip
└── Support-Agent-windows-x64.sha256
```

See `DESKTOP_BUILD.md` for the complete GUI development, packaging and acceptance process.

## Standalone behavior

Without endpoint registration, Support-Agent still runs the self-service solver locally. Unresolved tickets are preserved under:

```text
~/.support-agent/tickets/
```

The user still sees the exact reason automation stopped instead of receiving an invented fix.

# Central server test

The full server test uses three components: control server, registered endpoint and desktop app.

## 1. Start the local control server

### Windows PowerShell

```powershell
$env:SUPPORT_ADMIN_TOKEN="replace-with-a-long-random-admin-token"
$env:SUPPORT_BOOTSTRAP_TOKEN="replace-with-a-long-random-bootstrap-token"
$env:SUPPORT_MASTER_KEY="replace-with-at-least-32-random-characters"
$env:SUPPORT_ALLOW_HTTP="1"
support-agent-server --host 127.0.0.1 --port 8765
```

`SUPPORT_ALLOW_HTTP=1` is only for localhost testing. Use HTTPS in network deployments.

## 2. Register the user PC

```powershell
$env:SUPPORT_BOOTSTRAP_TOKEN="replace-with-a-long-random-bootstrap-token"
support-agent-endpoint register `
  --server-url http://127.0.0.1:8765 `
  --device-id test-pc-001 `
  --display-name "Test PC" `
  --bootstrap-token $env:SUPPORT_BOOTSTRAP_TOKEN `
  --allow-http
```

The endpoint credential is stored under `~/.support-agent/endpoint.json` with restrictive file permissions where supported.

Launch the desktop app:

```powershell
support-agent-user
```

The app automatically detects the endpoint configuration and uses the signed server channel.

## 3. Automatic ticketing

When the solver reaches a policy boundary, has no verified repair, or a repair fails verification, the registered endpoint submits a structured ticket to the control server automatically.

```bash
support-agent-admin list-tickets
support-agent-admin list-tickets --device-id test-pc-001
support-agent-admin ticket ticket-xxxxxxxxxxxx
```

Lifecycle updates:

```bash
support-agent-admin ticket-status ticket-xxxxxxxxxxxx acknowledged
support-agent-admin ticket-status ticket-xxxxxxxxxxxx resolved
support-agent-admin ticket-status ticket-xxxxxxxxxxxx closed
```

Retry email forwarding:

```bash
support-agent-admin forward-ticket ticket-xxxxxxxxxxxx
```

## Optional automatic email forwarding to IT

Ticket storage works without email. To forward each new ticket automatically, configure the server process:

```text
SUPPORT_TICKET_EMAIL=it@example.com
SUPPORT_FROM_EMAIL=support-agent@example.com
SUPPORT_SMTP_HOST=smtp.example.com
SUPPORT_SMTP_PORT=587
SUPPORT_SMTP_USERNAME=...
SUPPORT_SMTP_PASSWORD=...
```

SMTP credentials remain server-side and are never written into tickets.

## Administrator tasks

```bash
support-agent-admin list-devices
support-agent-admin list-tasks --device-id test-pc-001
support-agent-admin create-task --device-id test-pc-001 --action network_snapshot
support-agent-admin rotate-secret test-pc-001
support-agent-admin revoke test-pc-001
support-agent-admin activate test-pc-001
```

## Optional advisor models

Default behavior is deterministic and offline. A local or external model can be enabled only to explain already verified evidence; it cannot create or execute endpoint tools.

Local Ollama-compatible mode:

```bash
export SUPPORT_ADVISOR=ollama
export SUPPORT_MODEL_URL=http://127.0.0.1:11434
export SUPPORT_MODEL_NAME=your-installed-model
```

External OpenAI-compatible mode:

```bash
export SUPPORT_ADVISOR=openai_compatible
export SUPPORT_MODEL_URL=https://your-approved-provider.example
export SUPPORT_MODEL_NAME=approved-model
export SUPPORT_MODEL_API_KEY=secret
```

External mode redacts private IP addresses and selected device fields.

## Production status

The desktop build is intended for controlled endpoint testing. Before company deployment, add code signing, a signed Windows installer, organization TLS or mutual TLS, OS key-store integration for endpoint secrets, real administrator identities and roles, rate limiting, database backup/encryption, monitoring/retention policy and an independent security assessment.
