# Support-Agent Server-to-Endpoint Blueprint

## Runtime topology

```text
IT administrator
    |
    | bearer token
    v
Support-Agent control server
    |
    | fixed allowlisted task + HMAC signature
    v
Outbound endpoint poller on user PC
    |
    | validates device, expiry, nonce, signature and parameters
    v
Restricted endpoint executor
    |
    | signed structured result
    v
SQLite audit store
```

User computers expose no inbound management port. Each endpoint initiates outbound HTTPS polling.

## AI firewall

```text
Local/external model
      |
      | explanation request containing verified evidence
      v
Advisor adapter
      |
      +-- cannot create tasks
      +-- cannot call endpoint tools
      +-- cannot submit commands
      +-- external mode redacts private IPs and selected fields
```

Models explain evidence and preselected guides only. Task creation remains inside the deterministic policy broker.

## Current task allowlist

```text
network_snapshot   automatic read-only
ping_host          automatic read-only
dns_lookup         automatic read-only
flush_dns          Windows only, interactive consent required
```

There is no raw command, shell, PowerShell, remote desktop, file browser, registry editor, software installer or unrestricted server-access task.

## Device identities

The database stores a random salt and secret version, not the endpoint secret itself. The server derives each device secret with HMAC from:

```text
server master key + device ID + random salt + secret version
```

Rotation changes the salt and version, immediately invalidating the old endpoint secret. Devices can also be revoked or reactivated.

## Request security

Every endpoint request signs:

```text
HTTP method
request path
timestamp
random nonce
SHA-256 request-body digest
```

The server rejects:

- invalid signatures;
- timestamps outside the allowed clock window;
- reused nonces;
- revoked or unknown devices;
- altered task payloads;
- expired tasks;
- unexpected parameters;
- hostnames containing URLs, paths or shell metacharacters.

## Internet firewall

The optional documentation fetcher permits only explicitly allowlisted HTTPS hosts. Before connecting, it resolves the host and rejects private, loopback, link-local and reserved addresses. Redirects are validated again, response MIME types are restricted and downloads have a fixed maximum size.

## Server monitoring

Server health checks use a local administrator-maintained registry. The model and endpoint cannot supply arbitrary server URLs. Each registry entry contains an ID, an approved credential-free HTTPS health URL, expected status and timeout.

## Consent and verification

Read-only checks may run automatically. `flush_dns` returns `consent_required` when the endpoint is running without an interactive user session.

```text
DNS check before action
    |
    +-- passed --> action not needed
    |
    +-- failed --> user consent
                      |
                      +-- denied --> stop and record
                      |
                      +-- approved --> fixed ipconfig /flushdns arguments
                                           |
                                           v
                                      DNS check afterward
                                           |
                                           +-- passed --> verified fixed
                                           +-- failed --> escalate
```

A zero command return code alone is never considered proof of repair.

## Local test deployment

Required server environment variables:

```text
SUPPORT_ADMIN_TOKEN
SUPPORT_BOOTSTRAP_TOKEN
SUPPORT_MASTER_KEY
```

For direct localhost testing only:

```text
SUPPORT_ALLOW_HTTP=1
```

Start directly:

```text
support-agent-server --host 127.0.0.1 --port 8765
```

Or copy `.env.example` to `.env` and run:

```text
docker compose up --build
```

The compose profile binds the server only to `127.0.0.1`, runs as a non-root user, drops Linux capabilities, uses a read-only root filesystem and persists the audit database in a named volume.

## Endpoint enrollment

```text
support-agent-endpoint register \
  --server-url http://127.0.0.1:8765 \
  --device-id test-pc-001 \
  --display-name "Test PC" \
  --bootstrap-token <token> \
  --allow-http
```

The credential is saved under `~/.support-agent/endpoint.json` with restrictive permissions where supported.

## Production hardening still required

Before organizational deployment:

1. Put the server behind TLS or mutual TLS.
2. Store endpoint secrets in Windows Credential Manager, Keychain or a Linux secret service.
3. Replace static administrator tokens with authenticated identities, roles and short-lived sessions.
4. Add rate limiting and security alerting.
5. Encrypt backups and sensitive database fields.
6. Build signed Windows/Linux installers and signed update packages.
7. Complete a formal threat model, penetration test and independent security review.

Version 0.4 is ready for controlled local testing, not unrestricted production deployment.
