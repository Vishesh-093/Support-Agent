# Support-Agent

Support-Agent is an evidence-first self-service IT support system. It runs restricted diagnostics, gives users verified visual guidance, optionally uses a local or external language model only to explain verified evidence, and supports a secure central server that sends signed allowlisted tasks to outbound endpoint agents.

## Security model

```text
AI/advisor -> verified evidence only
Administrator -> authenticated control API
Control server -> signed allowlisted tasks
Endpoint -> outbound HTTPS polling
Endpoint executor -> fixed action IDs only
```

The application has no arbitrary shell, PowerShell, remote desktop, file browser, registry editor or unrestricted server-access function.

## Install for testing

Python 3.12 or newer is required.

```bash
python -m venv .venv
```

Activate the environment, then:

```bash
python -m pip install -e ".[dev]"
pytest
```

## Local standalone test

```bash
support-agent --os-name windows --os-version 11
```

The standalone mode runs gateway, internet and DNS diagnostics, selects only verified local guides, prints the packaged image paths and saves unresolved incidents under `incidents/`.

## Start a local control server

Generate three strong values and set:

```bash
export SUPPORT_ADMIN_TOKEN="replace-with-a-long-random-admin-token"
export SUPPORT_BOOTSTRAP_TOKEN="replace-with-a-long-random-bootstrap-token"
export SUPPORT_MASTER_KEY="replace-with-at-least-32-random-characters"
export SUPPORT_ALLOW_HTTP=1
```

Then run:

```bash
support-agent-server --host 127.0.0.1 --port 8765
```

`SUPPORT_ALLOW_HTTP=1` is only for localhost testing. Use HTTPS in any network deployment.

## Register an endpoint

```bash
support-agent-endpoint register \
  --server-url http://127.0.0.1:8765 \
  --device-id test-pc-001 \
  --display-name "Test PC" \
  --bootstrap-token "$SUPPORT_BOOTSTRAP_TOKEN" \
  --allow-http
```

The endpoint secret is saved under `~/.support-agent/endpoint.json` with restrictive file permissions where supported.

## Create and run a task

```bash
support-agent-admin create-task \
  --device-id test-pc-001 \
  --action network_snapshot

support-agent-endpoint once

support-agent-admin list-tasks --device-id test-pc-001
```

Consent-required DNS repair:

```bash
support-agent-admin create-task \
  --device-id test-pc-001 \
  --action flush_dns \
  --domain example.com

support-agent-endpoint once --interactive
```

## Device lifecycle

```bash
support-agent-admin list-devices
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
