# Support-Agent

A secure, evidence-first AI-assisted IT support and network diagnostic agent.

## What v0.1 does

- Detects the local default IPv4 gateway when supported.
- Pings the gateway and a public internet target.
- Performs DNS resolution automatically.
- Uses deterministic rules to classify the likely fault.
- Separates verified evidence from diagnosis and uncertainty.
- Saves unresolved incidents as structured JSON.
- Can optionally email an IT department through configured SMTP settings.

This release deliberately contains **no LLM integration and no automatic repair commands**. The diagnostic core must be reliable before an AI conversation layer is added.

## Security properties

- No `shell=True`.
- User-supplied targets are validated.
- Commands use fixed argument lists and timeouts.
- Signed endpoint requests use one-time nonces to prevent replay.
- The agent supports `insufficient_evidence` rather than guessing.
- It does not declare an issue fixed merely because a command ran.

## Install

```bash
python -m venv .venv
```

Activate the environment, then install:

```bash
python -m pip install -e ".[dev]"
```

## Run

```bash
support-agent
```

Custom DNS test:

```bash
support-agent --domain openai.com --internet-target 1.1.1.1
```

A non-zero exit code means the agent detected a likely fault or lacked enough evidence. An incident JSON file is written under `incidents/`.

## Optional IT email notification

Set these environment variables:

- `SUPPORT_SMTP_HOST`
- `SUPPORT_SMTP_PORT`
- `SUPPORT_FROM_EMAIL`
- `SUPPORT_IT_EMAIL`
- `SUPPORT_SMTP_USERNAME` (optional)
- `SUPPORT_SMTP_PASSWORD` (optional)

Then run:

```bash
support-agent --notify-it
```

Do not commit SMTP credentials or `.env` files.

## Test

```bash
pytest
```

## Architecture

```text
approved diagnostics -> validated structured results -> deterministic diagnosis -> user report / IT escalation
```

## Next milestone

Add safe, explicitly allowlisted repair actions with before-and-after verification. Only after that should an LLM be allowed to choose among approved tools and explain results.
