from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def generate_salt() -> str:
    return secrets.token_urlsafe(24)


def derive_device_secret(master_key: str, device_id: str, salt: str, version: int) -> str:
    material = f"{device_id}\n{salt}\n{version}".encode()
    digest = hmac.new(master_key.encode(), material, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def sign_payload(secret: str, payload: dict[str, Any]) -> str:
    return hmac.new(secret.encode(), canonical_json(payload), hashlib.sha256).hexdigest()


def verify_payload_signature(secret: str, payload: dict[str, Any], signature: str) -> bool:
    return hmac.compare_digest(sign_payload(secret, payload), signature)


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def sign_request(secret: str, method: str, path: str, timestamp: str, nonce: str, body: bytes = b"") -> str:
    message = "\n".join((method.upper(), path, timestamp, nonce, body_digest(body))).encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify_request_signature(secret: str, method: str, path: str, timestamp: str, nonce: str, body: bytes,
                             signature: str, *, maximum_clock_skew_seconds: int = 90) -> bool:
    try:
        sent_at = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - sent_at) > maximum_clock_skew_seconds:
        return False
    return hmac.compare_digest(sign_request(secret, method, path, timestamp, nonce, body), signature)
