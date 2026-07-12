from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any


REQUEST_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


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


def generate_request_nonce() -> str:
    return secrets.token_urlsafe(24)


def is_valid_request_nonce(nonce: str) -> bool:
    return bool(REQUEST_NONCE_PATTERN.fullmatch(nonce))


def sign_request(
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: bytes = b"",
) -> str:
    message = "\n".join(
        (method.upper(), path, timestamp, nonce, body_digest(body))
    ).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_request_signature(
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    body: bytes,
    signature: str,
    *,
    maximum_clock_skew_seconds: int = 90,
) -> bool:
    if not is_valid_request_nonce(nonce):
        return False
    try:
        sent_at = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - sent_at) > maximum_clock_skew_seconds:
        return False
    expected = sign_request(secret, method, path, timestamp, nonce, body)
    return hmac.compare_digest(expected, signature)
