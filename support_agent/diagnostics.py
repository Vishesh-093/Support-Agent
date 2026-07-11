from __future__ import annotations

import math
import platform
import re
import socket
import subprocess
import time
from datetime import datetime, timezone

from .models import DiagnosticResult, DiagnosticStatus
from .validation import validate_host

_TIME_PATTERNS = (
    re.compile(r"time[=<]\s*(?P<ms>[0-9.]+)\s*ms", re.IGNORECASE),
    re.compile(r"average\s*=\s*(?P<ms>[0-9.]+)ms", re.IGNORECASE),
)
_PACKET_LOSS_PATTERNS = (
    re.compile(r"(?P<loss>[0-9.]+)%\s*packet loss", re.IGNORECASE),
    re.compile(r"\((?P<loss>[0-9.]+)%\s*loss\)", re.IGNORECASE),
)


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def _extract_float(patterns: tuple[re.Pattern[str], ...], text: str, group: str) -> float | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            return float(match.group(group))
    return None


def _ping_command(target: str, timeout_seconds: float) -> list[str]:
    system = platform.system().lower()
    if system == "windows":
        return ["ping", "-n", "1", "-w", str(max(1, math.ceil(timeout_seconds * 1000))), target]
    if system in {"linux", "darwin"}:
        command = ["ping", "-c", "1"]
        if system == "linux":
            command.extend(["-W", str(max(1, math.ceil(timeout_seconds)))])
        return [*command, target]
    raise RuntimeError(f"unsupported operating system: {platform.system()}")


def ping_host(target: str, timeout_seconds: float = 4.0) -> DiagnosticResult:
    normalized = validate_host(target)
    started_at = datetime.now(timezone.utc)
    started = time.perf_counter()

    try:
        completed = subprocess.run(
            _ping_command(normalized, timeout_seconds),
            capture_output=True,
            text=True,
            timeout=timeout_seconds + 1,
            check=False,
            shell=False,
        )
    except FileNotFoundError:
        return DiagnosticResult(
            test="ping",
            status=DiagnosticStatus.UNKNOWN,
            target=normalized,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error="ping utility is not installed or is unavailable",
            evidence="The operating system could not start the ping utility.",
        )
    except subprocess.TimeoutExpired:
        return DiagnosticResult(
            test="ping",
            status=DiagnosticStatus.FAILED,
            target=normalized,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error="diagnostic timeout",
            evidence=f"Ping did not complete within {timeout_seconds + 1:.1f} seconds.",
        )

    output = "\n".join(part for part in (completed.stdout, completed.stderr) if part).strip()
    latency_ms = _extract_float(_TIME_PATTERNS, output, "ms")
    packet_loss = _extract_float(_PACKET_LOSS_PATTERNS, output, "loss")
    passed = completed.returncode == 0

    return DiagnosticResult(
        test="ping",
        status=DiagnosticStatus.PASSED if passed else DiagnosticStatus.FAILED,
        target=normalized,
        started_at=started_at,
        duration_ms=_elapsed_ms(started),
        error=None if passed else "target did not respond to ping",
        evidence=(
            f"Ping to {normalized} succeeded."
            if passed
            else f"Ping to {normalized} failed with return code {completed.returncode}."
        ),
        return_code=completed.returncode,
        metadata={
            "latency_ms": latency_ms,
            "packet_loss_percent": packet_loss,
        },
    )


def resolve_dns(domain: str, timeout_seconds: float = 4.0) -> DiagnosticResult:
    normalized = validate_host(domain)
    started_at = datetime.now(timezone.utc)
    started = time.perf_counter()
    previous_timeout = socket.getdefaulttimeout()
    socket.setdefaulttimeout(timeout_seconds)

    try:
        records = socket.getaddrinfo(normalized, None, type=socket.SOCK_STREAM)
        addresses = sorted({record[4][0] for record in records})
        return DiagnosticResult(
            test="dns_resolution",
            status=DiagnosticStatus.PASSED,
            target=normalized,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            evidence=f"DNS resolved {normalized} to {len(addresses)} unique address(es).",
            metadata={"addresses": addresses[:10]},
        )
    except socket.gaierror as exc:
        return DiagnosticResult(
            test="dns_resolution",
            status=DiagnosticStatus.FAILED,
            target=normalized,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error=str(exc),
            evidence=f"DNS resolution failed for {normalized}.",
        )
    except TimeoutError:
        return DiagnosticResult(
            test="dns_resolution",
            status=DiagnosticStatus.FAILED,
            target=normalized,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error="DNS lookup timed out",
            evidence=f"DNS resolution for {normalized} exceeded {timeout_seconds:.1f} seconds.",
        )
    finally:
        socket.setdefaulttimeout(previous_timeout)


def detect_default_gateway(timeout_seconds: float = 3.0) -> DiagnosticResult:
    started_at = datetime.now(timezone.utc)
    started = time.perf_counter()
    system = platform.system().lower()

    if system == "windows":
        command = ["route", "print", "-4", "0.0.0.0"]
    elif system == "linux":
        command = ["ip", "route", "show", "default"]
    elif system == "darwin":
        command = ["route", "-n", "get", "default"]
    else:
        return DiagnosticResult(
            test="default_gateway",
            status=DiagnosticStatus.UNKNOWN,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error=f"unsupported operating system: {platform.system()}",
            evidence="Default gateway detection is unavailable on this operating system.",
        )

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
            shell=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return DiagnosticResult(
            test="default_gateway",
            status=DiagnosticStatus.UNKNOWN,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error=type(exc).__name__,
            evidence="The default gateway command could not be completed.",
        )

    output = completed.stdout
    gateway: str | None = None
    if system == "linux":
        match = re.search(r"\bdefault\s+via\s+(\S+)", output)
        gateway = match.group(1) if match else None
    elif system == "darwin":
        match = re.search(r"^\s*gateway:\s*(\S+)", output, re.MULTILINE)
        gateway = match.group(1) if match else None
    else:
        for line in output.splitlines():
            columns = line.split()
            if len(columns) >= 3 and columns[0] == "0.0.0.0" and columns[1] == "0.0.0.0":
                gateway = columns[2]
                break

    if gateway is None:
        return DiagnosticResult(
            test="default_gateway",
            status=DiagnosticStatus.UNKNOWN,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error="default gateway not found",
            evidence="No default IPv4 gateway was found in the routing table.",
            return_code=completed.returncode,
        )

    try:
        gateway = validate_host(gateway)
    except ValueError:
        return DiagnosticResult(
            test="default_gateway",
            status=DiagnosticStatus.UNKNOWN,
            started_at=started_at,
            duration_ms=_elapsed_ms(started),
            error="routing output contained an invalid gateway",
            evidence="A gateway candidate was found but failed validation.",
            return_code=completed.returncode,
        )

    return DiagnosticResult(
        test="default_gateway",
        status=DiagnosticStatus.PASSED,
        target=gateway,
        started_at=started_at,
        duration_ms=_elapsed_ms(started),
        evidence=f"Default IPv4 gateway detected as {gateway}.",
        return_code=completed.returncode,
    )
