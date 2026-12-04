from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import HTTPException, Request

_NONCE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class AuthStore(Protocol):
    def get_device_credential(self, device_id: str) -> dict[str, Any] | None: ...
    def claim_nonce(
        self, device_id: str, nonce: str, *, max_age_seconds: int = 120
    ) -> bool: ...


@dataclass(frozen=True)
class DeviceCredential:
    secret: str
    scopes: frozenset[str]
    targets: frozenset[str]
    actions: frozenset[str]


def load_credentials(raw: str | None = None) -> dict[str, DeviceCredential]:
    try:
        config: dict[str, Any] = json.loads(raw if raw is not None else os.getenv("ASTRO_DEVICE_KEYS", "{}"))
    except json.JSONDecodeError as error:
        raise RuntimeError("ASTRO_DEVICE_KEYS must be valid JSON") from error
    credentials = {}
    for device_id, value in config.items():
        secret = value.get("secret", "")
        if len(secret) < 32:
            raise RuntimeError(f"Device secret for {device_id!r} must be at least 32 characters")
        credentials[device_id] = DeviceCredential(
            secret=secret,
            scopes=frozenset(value.get("scopes", [])),
            targets=frozenset(value.get("targets", [])),
            actions=frozenset(value.get("actions", [])),
        )
    return credentials


async def authenticate(request: Request, store: AuthStore,
                       credentials: dict[str, DeviceCredential], required_scope: str,
                       target: str | None = None, action: str | None = None) -> str:
    device_id = request.headers.get("X-Astro-Device", "")
    timestamp = request.headers.get("X-Astro-Timestamp", "")
    nonce = request.headers.get("X-Astro-Nonce", "")
    signature = request.headers.get("X-Astro-Signature", "")
    credential = credentials.get(device_id)
    if credential is None:
        dynamic = store.get_device_credential(device_id)
        if dynamic is not None:
            credential = DeviceCredential(
                secret=dynamic["secret"],
                scopes=frozenset(dynamic["scopes"]),
                targets=frozenset(dynamic["targets"]),
                actions=frozenset(dynamic["actions"]),
            )
    if not credential or not timestamp.isdecimal() or not _NONCE.fullmatch(nonce):
        raise HTTPException(status_code=401, detail="Invalid device authentication")
    if abs(time.time() - int(timestamp)) > 60:
        raise HTTPException(status_code=401, detail="Expired device authentication")
    if (
        required_scope not in credential.scopes
        or (target is not None and target not in credential.targets)
        or (action is not None and action not in credential.actions)
    ):
        raise HTTPException(status_code=403, detail="Device is not authorized for this action")

    body = await request.body()
    canonical = b".".join((
        timestamp.encode(), nonce.encode(), request.method.upper().encode(),
        request.url.path.encode(), body,
    ))
    expected = hmac.new(credential.secret.encode(), canonical, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.lower()):
        raise HTTPException(status_code=401, detail="Invalid device authentication")
    if not store.claim_nonce(device_id, nonce):
        raise HTTPException(status_code=401, detail="Authentication nonce already used")
    return device_id
