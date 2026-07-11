from __future__ import annotations

import ipaddress
import re

_HOST_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def validate_host(value: str) -> str:
    """Validate and normalize an IP address or DNS hostname.

    URLs, paths, whitespace, and shell metacharacters are rejected because the
    value is later passed as one fixed subprocess argument.
    """
    host = value.strip()
    if not host or host != value:
        raise ValueError("target must not be empty or contain surrounding whitespace")
    if len(host) > 253:
        raise ValueError("target is too long")
    if any(token in host for token in ("://", "/", "\\", " ", "\t", "\n", ";", "|", "&", "`", "$", "<", ">")):
        raise ValueError("target must be a plain hostname or IP address")

    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass

    candidate = host[:-1] if host.endswith(".") else host
    if not candidate or any(not _HOST_LABEL.fullmatch(label) for label in candidate.split(".")):
        raise ValueError("invalid hostname")
    return candidate.lower()
