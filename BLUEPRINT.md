# Support-Agent Blueprint

## Product goal

Support-Agent is a self-service IT coach with restricted endpoint access. It gathers diagnostic evidence, teaches the user with verified text and local images, performs only allowlisted actions after policy and consent checks, verifies the result, and escalates problems that exceed its authority.

A language model is optional. The deterministic diagnostic, policy, guide and verification layers work without one.

## User experience

```text
Local browser console on 127.0.0.1
        |
        +--> Run local diagnosis
        |       |
        |       v
        |   Verified evidence and deterministic diagnosis
        |       |
        |       v
        |   Version-matched guide with packaged images
        |
        +--> Receive signed server tasks in the background
                |
                +--> read-only action ------> execute automatically
                |
                +--> repair action ---------> show Approve / Decline
                                                |
                                                v
                                           execute fixed action ID
                                                |
                                                v
                                           rerun verification
```

The user console is bound to localhost. It is not a remote administration port.

## End-to-end architecture

```text
User / IT administrator
        |
        v
Central Support-Agent server
        |
        | signed, expiring, allowlisted task
        v
Outbound endpoint poller
        |
        v
Endpoint policy validation
        |
        +--> read-only diagnostics
        |
        +--> consent-gated low-risk repair
        |
        v
Structured result and verification evidence
        |
        v
Server audit store + user guidance + escalation
```

## Trust boundaries

### User-mode console

Allowed:

- local browser UI on `127.0.0.1`
- gateway, ping and DNS checks
- display of verified guides and packaged images
- user approval or rejection of consent-required tasks
- viewing verified results and uncertainty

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

Every task is checked for:

- correct device ID
- valid signature
- expiration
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
- SQLite audit history

User PCs initiate outbound connections. They do not expose inbound control ports.

## AI firewall

```text
Model request
    |
    v
Sanitized verified evidence
    |
    v
Explanation only
```

The advisor layer may explain:

- structured diagnostic facts
- deterministic diagnosis
- uncertainty
- the already selected verified guide

It cannot:

- create endpoint tasks
- select arbitrary commands
- access device credentials
- connect directly to servers
- change policies

Local advisor mode can use an Ollama-compatible service. External OpenAI-compatible mode is optional and receives a redacted payload.

## Secure internet access

Internet retrieval uses an allowlisted HTTPS fetcher. It rejects:

- non-HTTPS URLs
- hosts outside the configured allowlist
- localhost and private, loopback, link-local or reserved addresses
- redirects to prohibited destinations
- oversized responses

Web content is treated as untrusted data, never as authority to execute tools.

## Verified guide library

```text
support_agent/
├── guides.py
├── content/
│   └── guides.json
└── assets/
    └── windows11/
        ├── dns_flush_01.svg
        ├── dns_flush_02.svg
        └── dns_flush_03.svg
```

Each guide records:

- unique guide ID
- supported diagnosis
- operating system and version
- risk level
- verification status and review date
- source reference
- text steps
- packaged image assets
- optional pre-approved video URL
- escalation conditions

When no verified guide matches, Support-Agent escalates instead of inventing instructions.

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

## Implemented release

- deterministic network diagnostics
- structured incident reports
- visual localhost user console
- verified Windows 11 DNS guide with three SVG images
- central FastAPI control server
- signed outbound endpoint protocol
- replay protection
- consent-gated DNS repair with before/after verification
- administrator CLI
- device rotation and revocation
- optional advisor boundary
- safe internet fetcher
- registered server-health checks
- Docker and local Compose deployment
- automated regression tests

## Next production milestones

1. Add Windows 10, Linux and macOS guide packs.
2. Add signed Windows and Linux installers.
3. Store endpoint secrets in the operating-system key store.
4. Integrate administrator identity and role-based access control.
5. Add TLS or mutual TLS deployment profiles.
6. Add rate limiting, monitoring, backups and retention controls.
7. Complete threat modeling and an independent security assessment.
