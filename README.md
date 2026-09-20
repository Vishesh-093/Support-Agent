# Support-Agent

Support-Agent is an evidence-first self-service IT support system. A user describes the problem in plain language, the endpoint runs restricted diagnostics, attempts only approved low-risk repairs with consent, verifies the result, and automatically creates a clear IT ticket when self-service cannot continue safely.

## User flow

```text
User describes problem
        ↓
Restricted diagnostics
        ↓
Deterministic diagnosis
        ↓
Verified repair available?
  ├─ yes → ask permission → run allowlisted fix → verify again
  │          ├─ verified fixed → close self-service request
  │          └─ not verified → create ticket automatically
  └─ no  → explain why automation stopped → create ticket automatically
```

A generated ticket includes:

- the user request;
- verified diagnostic evidence;
- the diagnosis and confidence;
- attempted actions;
- the exact reason Support-Agent stopped;
- a bounded, redacted error log;
- a clear IT-facing summary;
- forwarding status.

## Security model

```text
AI/advisor -> verified evidence only
Administrator -> authenticated control API
Control server -> signed allowlisted tasks
Endpoint -> outbound HTTPS polling
Endpoint executor -> fixed action IDs only
User portal -> localhost-only solve / consent / ticket display
```

The application has no arbitrary shell, PowerShell, remote desktop, unrestricted file browser, registry editor or unrestricted server-access function.

## Install for testing

Python 3.12 or newer is required.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
pytest
```

### Linux or macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

## Test the self-service user portal

```bash
support-agent-user
```

Open `http://127.0.0.1:8770` if the browser does not open automatically.

Type a problem such as:

```text
Wi-Fi says connected but websites will not open.
```

Press **Solve my issue**.

The portal will show:

- what it verified;
- what diagnosis is supported by the evidence;
- any verified repair guide and images;
- an approval button if a safe repair is available;
- whether the follow-up test proved the issue was fixed;
- otherwise, the exact reason it could not continue;
- the error log attached to the ticket;
- the generated ticket ID and IT summary.

Without server registration, unresolved tickets are saved under `~/.support-agent/tickets/` instead of being lost.

# Central server test

The server test uses three terminals: server, administrator and user portal.

## 1. Start the local control server

Generate three strong values.

### Windows PowerShell

```powershell
$env:SUPPORT_ADMIN_TOKEN="replace-with-a-long-random-admin-token"
$env:SUPPORT_BOOTSTRAP_TOKEN="replace-with-a-long-random-bootstrap-token"
$env:SUPPORT_MASTER_KEY="replace-with-at-least-32-random-characters"
$env:SUPPORT_ALLOW_HTTP="1"
support-agent-server --host 127.0.0.1 --port 8765
```

### Linux or macOS

```bash
export SUPPORT_ADMIN_TOKEN="replace-with-a-long-random-admin-token"
export SUPPORT_BOOTSTRAP_TOKEN="replace-with-a-long-random-bootstrap-token"
export SUPPORT_MASTER_KEY="replace-with-at-least-32-random-characters"
export SUPPORT_ALLOW_HTTP=1
support-agent-server --host 127.0.0.1 --port 8765
```

`SUPPORT_ALLOW_HTTP=1` is only for localhost testing. Use HTTPS in any network deployment.

## 2. Register the user PC

### Windows PowerShell

```powershell
$env:SUPPORT_BOOTSTRAP_TOKEN="replace-with-a-long-random-bootstrap-token"
support-agent-endpoint register `
  --server-url http://127.0.0.1:8765 `
  --device-id test-pc-001 `
  --display-name "Test PC" `
  --bootstrap-token $env:SUPPORT_BOOTSTRAP_TOKEN `
  --allow-http
```

### Linux or macOS

```bash
support-agent-endpoint register \
  --server-url http://127.0.0.1:8765 \
  --device-id test-pc-001 \
  --display-name "Test PC" \
  --bootstrap-token "$SUPPORT_BOOTSTRAP_TOKEN" \
  --allow-http
```

The endpoint secret is saved under `~/.support-agent/endpoint.json` with restrictive file permissions where supported.

Now launch:

```bash
support-agent-user
```

The portal will poll the server in the background. Read-only IT tasks can run automatically. Consent-required actions appear to the user before execution.

## 3. Automatic ticketing

When the self-service solver reaches a policy boundary, has no verified repair, or a repair fails verification, the registered endpoint automatically submits a ticket to the control server.

View tickets:

```bash
support-agent-admin list-tickets
support-agent-admin list-tickets --device-id test-pc-001
support-agent-admin ticket ticket-xxxxxxxxxxxx
```

Update lifecycle:

```bash
support-agent-admin ticket-status ticket-xxxxxxxxxxxx acknowledged
support-agent-admin ticket-status ticket-xxxxxxxxxxxx resolved
support-agent-admin ticket-status ticket-xxxxxxxxxxxx closed
```

Retry forwarding:

```bash
support-agent-admin forward-ticket ticket-xxxxxxxxxxxx
```

## 4. Optional automatic email forwarding to IT

Ticket storage works without email configuration. To forward each new ticket automatically, configure the server process:

```text
SUPPORT_TICKET_EMAIL=it@example.com
SUPPORT_FROM_EMAIL=support-agent@example.com
SUPPORT_SMTP_HOST=smtp.example.com
SUPPORT_SMTP_PORT=587
SUPPORT_SMTP_USERNAME=...
SUPPORT_SMTP_PASSWORD=...
```

The email contains a concise IT summary and the bounded redacted error log. SMTP credentials are never included in the ticket.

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

Default behavior is deterministic and offline. A local or external model can be enabled only for explaining already verified evidence; it cannot create or execute endpoint tools.

Local Ollama-compatible mode:

```bash
export SUPPORT_ADVISOR=ollama
export SUPPORT_MODEL_URL=http://127.0.0.1:11434
export SUPPORT_MODEL_NAME=your-installed-model
support-agent
```

External OpenAI-compatible mode:

```bash
export SUPPORT_ADVISOR=openai_compatible
export SUPPORT_MODEL_URL=https://your-approved-provider.example
export SUPPORT_MODEL_NAME=approved-model
export SUPPORT_MODEL_API_KEY=secret
support-agent
```

External mode redacts private IP addresses and selected device fields.

## Production status

This release is intended for controlled testing. Before company deployment, add organization TLS or mutual TLS, OS key-store integration for endpoint secrets, real administrator identities and roles, rate limiting, database backup/encryption, signed installers, monitoring/retention policy, and an independent security assessment.
