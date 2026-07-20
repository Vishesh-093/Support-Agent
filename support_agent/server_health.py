from __future__ import annotations

import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field, TypeAdapter


class HealthTarget(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{1,63}$")
    url: str
    expected_status: int = 200
    timeout_seconds: float = Field(default=5, ge=1, le=30)


class HealthResult(BaseModel):
    id: str
    healthy: bool
    status_code: int | None
    latency_ms: float
    error: str | None = None


class HealthRegistry:
    def __init__(self, path: str | Path) -> None:
        payload = Path(path).read_text(encoding="utf-8")
        self.targets = {target.id: target for target in TypeAdapter(list[HealthTarget]).validate_json(payload)}
        for target in self.targets.values():
            parsed = urlparse(target.url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError(f"health target {target.id} must be a credential-free HTTPS URL")

    def check(self, target_id: str) -> HealthResult:
        target = self.targets.get(target_id)
        if not target:
            raise ValueError("unknown server health target")
        started = time.perf_counter()
        request = urllib.request.Request(target.url, method="GET", headers={"User-Agent": "Support-Agent/0.4"})
        try:
            with urllib.request.urlopen(request, timeout=target.timeout_seconds) as response:
                response.read(1024)
                status = response.status
            return HealthResult(id=target.id, healthy=status == target.expected_status, status_code=status,
                                latency_ms=round((time.perf_counter() - started) * 1000, 2))
        except Exception as exc:
            return HealthResult(id=target.id, healthy=False, status_code=None,
                                latency_ms=round((time.perf_counter() - started) * 1000, 2),
                                error=f"{type(exc).__name__}: {exc}")
