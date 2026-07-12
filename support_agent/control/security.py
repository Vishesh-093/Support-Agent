from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def generate_device_secret() -> str:
    return secrets.token_urlsafe(32)


def sign_payload(secret: str, payload: dict[str, Any]) -> str:
    return hmac.new(secret.encode("utf-8"), canonical_json(payload), hashlib.sha256).hexdigest()


def verify_payload_signature(secret: str, payload: dict[str, Any], signature: str) -> bool:
    return hmac.compare_digest(sign_payload(secret, payload), signature)


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sign_request(secret: str, method: str, path: str, timestamp: str, body: bytes = b"") -> str:
    message = "\n".join((method.upper(), path, timestamp, body_digest(body))).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_request_signature(
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    body: bytes,
    signature: str,
    *,
    maximum_clock_skew_seconds: int = 90,
) -> bool:
    try:
        sent_at = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - sent_at) > maximum_clock_skew_seconds:
        return False
    expected = sign_request(secret, method, path, timestamp, body)
    return hmac.compare_digest(expected, signature)
