# Support-Agent Server-to-Endpoint Blueprint

## Runtime topology

```text
IT administrator
    |
    | Bearer admin token
    v
Support-Agent control server
    |
    | queued allowlisted task
    | HMAC-signed with device secret
    v
Outbound endpoint poller on user PC
    |
    | validates signature, target, expiry and parameters
    v
Restricted local action executor
    |
    | structured result signed on return
    v
Control server SQLite audit store
```

User PCs do not expose inbound management ports. Each endpoint initiates outbound HTTPS requests to the control server.

## Current allowlisted actions

```text
network_snapshot   read-only, automatic
ping_host          read-only, automatic
dns_lookup         read-only, automatic
flush_dns          Windows only, user consent required
```

There is no raw command, script, PowerShell, shell, file-browser, remote-desktop or unrestricted server-access action.

## Security firewall

The policy broker rejects:

- unknown action IDs;
- unexpected parameters;
- URLs, paths, whitespace and shell metacharacters in host targets;
- expired tasks;
- tasks signed for another device;
- task payloads changed after signing;
- requests outside the accepted clock-skew window;
- request signatures replayed with an already consumed per-device nonce;
- remote plain-HTTP endpoint connections unless explicitly enabled for development.

Each registered device receives an independent random secret. The secret signs both
task envelopes and endpoint HTTP requests. Each request includes a random nonce in
the signature, and the server atomically records recently consumed nonces so a
captured request cannot be accepted twice.

## Consent boundary

Read-only checks may execute automatically. `flush_dns` requires an interactive endpoint session. A background endpoint returns `consent_required` rather than executing it silently.

The DNS action follows:

```text
DNS test before action
    |
    +-- passed --> action not needed
    |
    +-- failed --> request user consent
                      |
                      +-- declined --> stop and report
                      |
                      +-- approved --> run fixed ipconfig /flushdns arguments
                                           |
                                           v
                                      DNS test after action
                                           |
                                           +-- passed --> verified fixed
                                           +-- failed --> escalate
```

A successful command return code alone is not treated as proof of repair.

## Server configuration

Required environment variables:

```text
SUPPORT_ADMIN_TOKEN
SUPPORT_BOOTSTRAP_TOKEN
```

Optional:

```text
SUPPORT_CONTROL_DB=support-control.db
SUPPORT_ALLOW_HTTP=1   # local development only
```

Run:

```text
support-agent-server --host 127.0.0.1 --port 8765
```

Place the server behind a TLS reverse proxy before using it over a network.

## Endpoint registration

```text
support-agent-endpoint register \
  --server-url https://support.company.example \
  --device-id laptop-001 \
  --display-name "Reception Laptop 1" \
  --bootstrap-token <one-time-bootstrap-token>
```

Store the returned values securely as:

```text
SUPPORT_SERVER_URL
SUPPORT_DEVICE_ID
SUPPORT_DEVICE_SECRET
```

Run one polling cycle:

```text
support-agent-endpoint once
```

Run continuously:

```text
support-agent-endpoint poll
```

Use `--interactive` only on a visible user session when consent-required actions should be offered.

## Administrative task example

Create a task with an authenticated HTTP request:

```text
POST /v1/admin/tasks
Authorization: Bearer <admin-token>
Content-Type: application/json

{
  "device_id": "laptop-001",
  "action": "network_snapshot",
  "parameters": {
    "domain": "example.com",
    "internet_target": "1.1.1.1"
  },
  "ttl_seconds": 300
}
```

The endpoint receives only the registered action and validated parameters.

## Production hardening still required

Before company deployment:

1. Store device secrets in an operating-system key store or secrets manager, not plain environment files.
2. Use TLS certificates and preferably mutual TLS.
3. Replace static admin tokens with authenticated users, roles and short-lived sessions.
4. Add device revocation and secret rotation.
5. Encrypt sensitive database fields at rest.
6. Add server rate limiting and alerting.
7. Add signed software updates and package integrity verification.
8. Run a threat model and independent security review.

This milestone is a secure prototype, not yet a production remote-management platform.
