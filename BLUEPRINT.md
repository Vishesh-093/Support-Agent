# Support-Agent Blueprint

## Product goal

Support-Agent is a self-service IT coach with restricted endpoint access. A user describes the problem, the agent gathers evidence, attempts only verified low-risk repairs, verifies the outcome, and automatically creates a clear IT ticket when it reaches a policy, evidence or repair boundary.

A language model is optional. Diagnostics, policy enforcement, ticket construction and verification work without one.

## User experience

```text
Local browser portal on 127.0.0.1
        |
        v
User enters: "What is not working?"
        |
        v
Restricted diagnostics
        |
        v
Deterministic diagnosis
        |
        +--> verified low-risk repair exists
        |         |
        |         v
        |     Ask user consent
        |         |
        |         v
        |     Execute fixed action ID
        |         |
        |         v
        |     Rerun verification
        |         |
        |         +--> verified fixed ---> show success
        |         |
        |         +--> verification fails
        |                    |
        |                    v
        |              Auto-create ticket
        |
        +--> no verified repair / insufficient evidence / unsupported issue
                              |
                              v
                        Explain why stopped
                              |
                              v
                        Auto-create ticket
```

The portal displays the stop reason, evidence, attempted actions, error log, ticket ID and IT summary. If the endpoint is not registered, the ticket is stored locally rather than discarded.

## Ticket path

```text
Self-service escalation
        |
        v
Structured ticket builder
        |
        +--> redact secret-like values
        +--> bound error log size
        +--> attach diagnostic evidence
        +--> attach attempted actions
        +--> state exact automation boundary
        |
        v
Signed endpoint submission
        |
        v
Central SQLite ticket store
        |
        +--> optional SMTP forward to IT
        |
        +--> admin lifecycle
              open -> forwarded -> acknowledged -> resolved -> closed
```

SMTP failure never destroys the ticket. The server records the forwarding error and the administrator can retry forwarding later.

## End-to-end architecture

```text
User portal
   |
   +--> local restricted diagnostics
   +--> verified repair consent
   +--> ticket view
   |
   v
Outbound endpoint client
   |
   | signed request + nonce
   v
Support-Agent control server
   |
   +--> policy / task broker
   +--> ticket store
   +--> optional SMTP ticket forwarding
   +--> administrator API
   |
   v
IT support workflow
```

User PCs initiate outbound connections. They do not expose inbound control ports.

## Trust boundaries

### User-mode portal

Allowed:

- localhost UI on `127.0.0.1`
- gateway, ping and DNS checks
- display of verified guides and packaged images
- one-click solve request
- approval or rejection of consent-required repairs
- viewing diagnostic evidence, uncertainty, stop reason and ticket information

Not allowed:

- arbitrary shell commands
- unrestricted file or registry access
- password, browser-history, microphone or camera access
- remote desktop
- direct server administration

### Endpoint executor

The endpoint accepts fixed action IDs only:

```text
network_snapshot
ping_host
dns_lookup
flush_dns
```

Every server task is checked for:

- correct device ID
- valid signature
- expiration
- replay nonce
- action allowlist membership
- exact parameter schema
- user consent when required

There is no command-string parameter.

### Central control server

The server provides:

- authenticated administrator API
- device enrollment
- device secret derivation, rotation and revocation
- HMAC-signed task envelopes
- nonce-bound signed requests and replay rejection
- one-time task claiming and result submission
- ticket persistence and lifecycle state
- optional server-side SMTP forwarding
- SQLite audit history

## Anti-hallucination / evidence boundary

```text
diagnostic tools
    -> validated structured evidence
    -> deterministic diagnosis
    -> verified repair mapping
    -> verified guide
    -> explanation
```

Rules:

1. A user-reported problem is not declared solved merely because a diagnostic passed.
2. A repair is not declared successful until its follow-up verification passes.
3. Unsupported diagnoses are escalated instead of mapped to invented fixes.
4. Missing visual/video guidance causes omission or escalation, not generated instructions.
5. The optional model can explain evidence but cannot create tools, tasks or commands.

## Ticket contents

Each ticket can contain:

- user request
- device ID
- severity
- verified diagnosis and confidence
- diagnostic evidence
- attempted actions
- exact stop reason
- bounded and redacted error log
- user-facing response
- IT-facing summary
- creation and forwarding timestamps
- forwarding error, if any

## Permission tiers

### Automatic read-only

- gateway detection
- ping and packet-loss checks
- DNS resolution
- approved network snapshot
- registered read-only server-health checks

### User confirmation required

- flush DNS cache
- future allowlisted adapter, application or approved-service restart actions

### IT-only

- firewall and security-policy changes
- account, credential and directory changes
- software installation or removal
- registry modifications
- certificate changes
- server configuration and restart
- database changes
- unrestricted scripts or remote shell access

## Implemented release v0.6

- one-click **Solve my issue** portal
- deterministic network diagnostics
- verified Windows 11 DNS repair guide and SVG images
- consent-gated DNS repair
- before/after verification
- automatic escalation when no verified repair exists
- automatic escalation when a repair cannot be verified
- automatic escalation when network health does not prove the user's reported problem is solved
- structured ticket generation
- bounded/redacted error logs
- central ticket persistence
- ticket lifecycle administration
- optional SMTP forwarding to IT
- signed outbound endpoint protocol
- replay protection
- device rotation and revocation
- administrator CLI
- optional advisor boundary
- safe internet fetcher
- registered server-health checks
- Docker/local Compose deployment
- regression tests

## Next production milestones

1. Add Windows 10, Linux and macOS guide packs.
2. Add printer, VPN, application and approved-service diagnostic/repair mappings.
3. Add signed Windows and Linux installers.
4. Store endpoint secrets in the operating-system key store.
5. Integrate administrator identity and role-based access control.
6. Add TLS or mutual TLS deployment profiles.
7. Add ticket ownership, assignment, SLA timers and IT response-to-user messaging.
8. Add rate limiting, monitoring, backups and retention controls.
9. Complete threat modeling and an independent security assessment.
