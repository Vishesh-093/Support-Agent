# Support-Agent

Support-Agent is an evidence-first self-service IT support system. It runs restricted diagnostics, gives users verified visual guidance, optionally uses a local or external language model only to explain verified evidence, and supports a secure central server that sends signed allowlisted tasks to outbound endpoint agents.

## Security model

```text
AI/advisor -> verified evidence only
Administrator -> authenticated control API
Control server -> signed allowlisted tasks
Endpoint -> outbound HTTPS polling
Endpoint executor -> fixed action IDs only
User console -> localhost-only visual guidance and consent
```

The application has no arbitrary shell, PowerShell, remote desktop, file browser, registry editor or unrestricted server-access function.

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

## Launch the visual user app

```bash
support-agent-user
```

The browser opens at `http://127.0.0.1:8770`. The interface is bound to the local computer only.

Without endpoint registration, the app runs in standalone mode. Press **Run local diagnosis** to perform gateway, internet and DNS checks. When a matching verified guide exists, the interface displays the packaged step images. It does not invent a video when no approved video is registered.

## Local standalone CLI test

```bash
support-agent --os-name windows --os-version 11
```

The standalone CLI runs gateway, internet and DNS diagnostics, selects only verified local guides, prints the packaged image paths and saves unresolved incidents under `incidents/`.

# Central server test

The server test uses three terminals: server, administrator and user app.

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

Run this in a second terminal using the same bootstrap token.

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

Now start the visual user app:

```bash
support-agent-user
```

After registration, the app polls the server in the background. Read-only tasks run automatically. Consent-required tasks appear as **Approve** and **Decline** buttons.

## 3. Send a task from the administrator terminal

Set the same administrator token used by the server.

### Windows PowerShell

```powershell
$env:SUPPORT_ADMIN_TOKEN="replace-with-a-long-random-admin-token"
support-agent-admin create-task `
  --device-id test-pc-001 `
  --action network_snapshot
```

### Linux or macOS

```bash
export SUPPORT_ADMIN_TOKEN="replace-with-a-long-random-admin-token"
support-agent-admin create-task \
  --device-id test-pc-001 \
  --action network_snapshot
```

The user app should automatically receive the task and show the resulting diagnosis.

Consent-required DNS repair:

```bash
support-agent-admin create-task \
  --device-id test-pc-001 \
  --action flush_dns \
  --domain example.com
```

The repair does not run silently. It waits in the user app for approval, executes the fixed allowlisted action, and verifies DNS afterward.

## Administration

```bash
support-agent-admin list-devices
support-agent-admin list-tasks --device-id test-pc-001
support-agent-admin rotate-secret test-pc-001
support-agent-admin revoke test-pc-001
support-agent-admin activate test-pc-001
```

After secret rotation, update the endpoint configuration with the newly returned secret.

## Optional advisor models

Default behavior is deterministic and offline.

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

External mode redacts private IP addresses and selected device fields. The model cannot create or execute tasks; it can only explain verified evidence and an already selected guide.

## Server health registry

Copy `config/server_health.example.json`, add only approved HTTPS health URLs, then:

```bash
support-agent-admin check-server --registry config/server_health.json public-example
```

## Production status

This release is ready for controlled local testing. Before company deployment, add TLS termination or mutual TLS, OS key-store integration for endpoint secrets, real administrator identities and roles, rate limiting, database backup/encryption, signed installers and an independent security assessment.
