from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .providers import validate_supabase_endpoint


class SupabaseStore:
    """Persistent application state backed by private Supabase REST tables."""

    def __init__(
        self,
        url: str,
        service_role_key: str,
        *,
        client: httpx.Client | None = None,
        allowed_hosts: set[str] | None = None,
    ) -> None:
        validate_supabase_endpoint(url, allowed_hosts)
        if not service_role_key:
            raise ValueError("A Supabase service-role key is required for persistent storage")
        self.base_url = url.rstrip("/") + "/rest/v1"
        self._service_role_key = service_role_key
        self._client = client or httpx.Client(timeout=8, follow_redirects=False)

    def _request(
        self,
        method: str,
        resource: str,
        *,
        params: dict[str, str] | None = None,
        payload: Any = None,
        prefer: str | None = None,
    ) -> Any:
        headers = {
            "apikey": self._service_role_key,
            "Authorization": f"Bearer {self._service_role_key}",
        }
        if prefer:
            headers["Prefer"] = prefer
        response = self._client.request(
            method,
            f"{self.base_url}/{resource}",
            params=params,
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        if not response.content:
            return None
        return response.json()

    def _rpc(self, function: str, payload: dict[str, Any]) -> Any:
        return self._request("POST", f"rpc/{function}", payload=payload)

    def _delete(self, table: str, filters: dict[str, str]) -> None:
        self._request("DELETE", table, params=filters, prefer="return=minimal")

    def _insert(
        self,
        table: str,
        payload: dict[str, Any] | list[dict[str, Any]],
        *,
        prefer: str = "return=minimal",
    ) -> Any:
        return self._request("POST", table, payload=payload, prefer=prefer)

    def _select(
        self,
        table: str,
        *,
        select: str = "*",
        filters: dict[str, str] | None = None,
        order: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        params = {"select": select, **(filters or {})}
        if order:
            params["order"] = order
        if limit is not None:
            params["limit"] = str(limit)
        result = self._request("GET", table, params=params)
        if not isinstance(result, list):
            raise RuntimeError(f"Supabase returned an invalid response for {table}")
        return result

    def initialize(self) -> None:
        self._rpc("astro_cleanup_expired_state", {})

    @staticmethod
    def _eq(value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'eq."{escaped}"'

    def get(self, key: str) -> dict[str, Any] | None:
        rows = self._select(
            "astro_knowledge",
            select="payload",
            filters={"key": self._eq(key)},
            limit=1,
        )
        return rows[0]["payload"] if rows else None

    def put(self, key: str, payload: dict[str, Any]) -> None:
        self._insert(
            "astro_knowledge",
            {
                "key": key,
                "payload": payload,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def delete_knowledge(self, key: str) -> None:
        self._delete("astro_knowledge", {"key": self._eq(key)})

    def queue_knowledge_sync(self, key: str, payload: dict[str, Any]) -> None:
        self._insert(
            "astro_knowledge_sync",
            {"key": key, "payload": payload, "queued_at": time.time()},
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def get_queued_knowledge_sync(self, key: str) -> dict[str, Any] | None:
        rows = self._select(
            "astro_knowledge_sync",
            select="payload",
            filters={"key": self._eq(key)},
            limit=1,
        )
        return rows[0]["payload"] if rows else None

    def clear_queued_knowledge_sync(self, key: str) -> None:
        self._delete("astro_knowledge_sync", {"key": self._eq(key)})

    def put_device_credential(
        self,
        device_id: str,
        secret: str,
        user_id: str,
        expires_at: float,
        scopes: tuple[str, ...],
        targets: tuple[str, ...],
        actions: tuple[str, ...],
    ) -> None:
        self._insert(
            "astro_device_credentials",
            {
                "device_id": device_id,
                "secret": secret,
                "user_id": user_id,
                "scopes": list(scopes),
                "targets": list(targets),
                "actions": list(actions),
                "expires_at": expires_at,
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )

    def get_device_credential(self, device_id: str) -> dict[str, Any] | None:
        now = time.time()
        rows = self._select(
            "astro_device_credentials",
            select="secret,user_id,scopes,targets,actions,expires_at",
            filters={
                "device_id": self._eq(device_id),
                "expires_at": f"gt.{now}",
            },
            limit=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "secret": row["secret"],
            "user_id": row["user_id"],
            "scopes": row["scopes"],
            "targets": row["targets"],
            "actions": row["actions"],
            "expires_at": row["expires_at"],
        }

    def revoke_user_credentials(self, user_id: str) -> None:
        self._delete("astro_device_credentials", {"user_id": self._eq(user_id)})

    def check_rate_limit(
        self,
        subject: str,
        *,
        limit: int = 30,
        window_seconds: int = 60,
    ) -> bool:
        result = self._rpc(
            "astro_check_rate_limit",
            {
                "p_subject": subject,
                "p_limit": limit,
                "p_window_seconds": window_seconds,
            },
        )
        if not isinstance(result, bool):
            raise RuntimeError("Supabase returned an invalid rate-limit response")
        return result

    def audit(
        self,
        event: str,
        *,
        user_id: str | None = None,
        device_id: str | None = None,
        detail: str | None = None,
    ) -> None:
        self._insert(
            "astro_audit_events",
            {
                "user_id": user_id,
                "device_id": device_id,
                "event": event,
                "detail": detail,
                "created_at": time.time(),
            },
        )

    def is_security_blocked(self, subject: str) -> tuple[bool, str]:
        rows = self._select(
            "astro_security_blocks",
            select="reason",
            filters={
                "subject": self._eq(subject),
                "blocked_until": f"gt.{time.time()}",
            },
            limit=1,
        )
        return (True, rows[0]["reason"]) if rows else (False, "")

    def register_security_strike(self, subject: str, reason: str) -> tuple[int, float]:
        result = self._rpc(
            "astro_register_security_strike",
            {"p_subject": subject, "p_reason": reason},
        )
        if not isinstance(result, list) or not result:
            raise RuntimeError("Supabase returned an invalid security-strike response")
        return int(result[0]["strikes"]), float(result[0]["blocked_until"])

    def record_security_alert(
        self,
        severity: str,
        subject: str,
        event: str,
        detail: str,
        emailed: bool,
    ) -> int:
        rows = self._insert(
            "astro_security_alerts",
            {
                "severity": severity,
                "subject": subject,
                "event": event,
                "detail": detail,
                "emailed": emailed,
                "created_at": time.time(),
            },
            prefer="return=representation",
        )
        if not isinstance(rows, list) or not rows:
            raise RuntimeError("Supabase did not return the security alert ID")
        return int(rows[0]["id"])

    def replace_code_findings(self, findings: list[dict[str, Any]]) -> None:
        self._rpc("astro_replace_code_findings", {"p_findings": findings})

    def admin_snapshot(self) -> dict[str, Any]:
        return {
            "audit": self._select(
                "astro_audit_events", order="created_at.desc", limit=100
            ),
            "alerts": self._select(
                "astro_security_alerts", order="created_at.desc", limit=100
            ),
            "blocks": self._select(
                "astro_security_blocks", order="blocked_until.desc", limit=100
            ),
            "findings": self._select(
                "astro_code_findings",
                order="severity.desc,file.asc,line.asc",
                limit=200,
            ),
        }

    def append_conversation(
        self, subject: str, session_id: str, role: str, text: str
    ) -> None:
        self._rpc(
            "astro_append_conversation",
            {
                "p_subject": subject,
                "p_session_id": session_id,
                "p_role": role,
                "p_text": text,
            },
        )

    def get_conversation(
        self, subject: str, session_id: str, limit: int = 20
    ) -> list[dict[str, str]]:
        rows = self._select(
            "astro_conversation_messages",
            select="role,text",
            filters={
                "subject": self._eq(subject),
                "session_id": self._eq(session_id),
            },
            order="id.desc",
            limit=limit,
        )
        return [
            {"role": row["role"], "text": row["text"]}
            for row in reversed(rows)
        ]

    def clear_conversation(self, subject: str, session_id: str) -> None:
        self._delete(
            "astro_conversation_messages",
            {"subject": self._eq(subject), "session_id": self._eq(session_id)},
        )

    def claim_nonce(
        self, device_id: str, nonce: str, *, max_age_seconds: int = 120
    ) -> bool:
        result = self._rpc(
            "astro_claim_nonce",
            {
                "p_device_id": device_id,
                "p_nonce": nonce,
                "p_max_age_seconds": max_age_seconds,
            },
        )
        if not isinstance(result, bool):
            raise RuntimeError("Supabase returned an invalid nonce response")
        return result
