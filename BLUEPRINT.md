# Support-Agent Blueprint

## Product goal

Support-Agent is a local self-service IT coach. It quietly gathers restricted diagnostic evidence, teaches the user one safe repair step at a time, verifies the result, and escalates only when the problem exceeds its authority.

The current build does not use OpenAI, an LLM, a cloud service, or an external API.

## Core data flow

```text
User reports or experiences a problem
        |
        v
Read-only local diagnostics
        |
        v
Validated structured evidence
        |
        v
Deterministic diagnosis rules
        |
        +---- no verified diagnosis ----> incident report + IT escalation
        |
        v
Version-matched verified guide lookup
        |
        +---- no verified guide --------> incident report + IT escalation
        |
        v
Text instructions + local fix images + optional approved video link
        |
        v
User completes one low-risk step
        |
        v
Diagnostics run again to verify the result
        |
        +---- still failing ------------> next approved step or IT escalation
        |
        +---- passed -------------------> explain what was fixed
```

## Trust boundaries

### User-mode process

Allowed:

- conversation and teaching UI
- ping, DNS, gateway, interface, disk and approved service-state checks
- reading approved health information
- selecting verified local guides
- creating incident reports

Not allowed:

- unrestricted shell commands
- password, browser, document, microphone or camera access
- arbitrary file or registry changes
- remote administration
- server administrator credentials

### Restricted privileged helper — future milestone

The helper will accept fixed action IDs only, for example:

```text
flush_dns
renew_dhcp
restart_approved_service
restart_network_adapter
```

It will reject command strings, scripts and unknown parameters. Every action will require policy validation, audit logging and before/after verification.

## Anti-hallucination design

```text
diagnostic tools -> validated evidence -> deterministic rules -> verified guide -> explanation
```

Rules:

1. A fault cannot be claimed without diagnostic evidence.
2. A repair cannot be declared successful until the relevant diagnostic passes afterward.
3. A guide must match the diagnosis, operating system and version.
4. Only guides marked `verified=true` and within the allowed risk level may be shown.
5. Images must exist inside the installed package.
6. Video links must be pre-approved in the local catalog; the agent does not search the internet.
7. When no verified guide exists, the agent must escalate rather than invent instructions.

## Guide library

```text
support_agent/
├── guides.py                 # guide schema, OS matching and rendering
├── content/
│   └── guides.json           # curated guide catalog
└── assets/
    └── windows11/
        ├── dns_flush_01.svg
        ├── dns_flush_02.svg
        └── dns_flush_03.svg
```

Each guide records:

- unique guide ID
- supported diagnosis
- operating system and versions
- risk level
- verification status
- review date and reviewer
- source name and reference
- text steps
- local image assets
- optional approved video URL
- escalation conditions

## Permission tiers

### Automatic read-only

- gateway detection
- ping and packet-loss checks
- DNS resolution
- network-interface state
- disk-space checks
- approved service-state checks
- approved server health endpoints in a future central service

### User confirmation required — future milestone

- flush DNS cache
- renew DHCP
- restart an application
- restart an approved service
- restart a network adapter
- clear an approved application cache

### IT-only

- firewall and security-policy changes
- account, credential and directory changes
- software installation or removal
- registry modifications
- certificate changes
- server configuration
- database changes
- unrestricted scripts or remote shell access

## Current implemented milestone

- evidence-first network diagnostics
- deterministic diagnoses
- incident reports
- local verified guide catalog
- Windows 11 DNS repair lesson
- three local SVG visual steps
- refusal/escalation when a matching guide is unavailable
- optional field for a pre-approved video link

## Next build milestones

1. Add an interactive one-step-at-a-time coaching session.
2. Add an allowlisted privileged helper for DNS flush with explicit consent.
3. Re-run DNS diagnostics automatically after the action.
4. Add Windows 10, Linux and macOS guide packs.
5. Add restricted disk, application and approved-service diagnostics.
6. Add a local audit database.
7. Add a central read-only server-health service only after authentication and authorization are designed.
