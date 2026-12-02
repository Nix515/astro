import importlib
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from astro.security import inspect_output, inspect_text, inspect_value
from astro.store import SQLiteStore
from starlette.requests import Request


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SQLiteStore(Path(self.temp.name) / "security.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_sql_injection_is_rejected(self):
        result = inspect_text("' OR 1=1; DROP TABLE knowledge; --")
        self.assertFalse(result.allowed)

    def test_binary_and_hex_payloads_are_rejected(self):
        self.assertFalse(inspect_text("0101010101010101").allowed)
        self.assertFalse(inspect_text("A" * 32).allowed)

    def test_programming_languages_are_rejected_but_math_is_allowed(self):
        self.assertFalse(inspect_text("def hello(): return 1").allowed)
        self.assertFalse(inspect_text("const value = 42;").allowed)
        self.assertTrue(inspect_text("(123 + 456) * 0.5").allowed)

    def test_nested_input_is_scanned(self):
        result = inspect_value({"parameters": {"command": "<script>alert(1)</script>"}})
        self.assertFalse(result.allowed)

    def test_extreme_json_nesting_is_rejected(self):
        value = "safe"
        for _ in range(20):
            value = {"nested": value}
        result = inspect_value(value)
        self.assertFalse(result.allowed)
        self.assertIn("too_deep", result.reason)

    def test_external_output_must_match_safe_schema(self):
        safe = {
            "answer": "The calculation is 2 + 2 = 4.",
            "results": [{
                "title": "Arithmetic",
                "link": "https://example.org/math",
                "snippet": "A simple calculation.",
            }],
        }
        self.assertTrue(inspect_output(safe).allowed)
        self.assertFalse(inspect_output({"answer": "def payload(): return 1"}).allowed)
        self.assertFalse(inspect_output({"answer": "ok", "debug": {"token": "secret"}}).allowed)
        self.assertFalse(inspect_output({"answer": "ok", "results": [{"link": "javascript:alert(1)"}]}).allowed)

    def test_security_strikes_progressively_block_subject(self):
        strikes, _ = self.store.register_security_strike("203.0.113.10", "injection")
        self.assertEqual(strikes, 1)
        blocked, reason = self.store.is_security_blocked("203.0.113.10")
        self.assertTrue(blocked)
        self.assertEqual(reason, "injection")


class SecurityMiddlewareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.frontend = Path(cls.temp.name) / "frontend"
        cls.frontend.mkdir()
        (cls.frontend / "index.html").write_text(
            "<!doctype html><title>Astro test frontend</title>",
            encoding="utf-8",
        )
        (cls.frontend / "main.js").write_text("window.astroTest = true;", encoding="utf-8")
        cls.environment = patch.dict(os.environ, {
            "ASTRO_SQLITE_PATH": str(Path(cls.temp.name) / "api.db"),
            "ASTRO_LOG_PATH": str(Path(cls.temp.name) / "api.log"),
            "ASTRO_FRONTEND_DIR": str(cls.frontend),
            "ASTRO_DEVICE_KEYS": "{}",
            "ASTRO_CORS_ORIGINS": "https://syncbeats.space",
            "SUPABASE_URL": "",
            "SUPABASE_ANON_KEY": "",
            "SUPABASE_SERVICE_ROLE_KEY": "",
        })
        cls.environment.start()
        from fastapi.testclient import TestClient

        cls.module = importlib.import_module("astro.app")
        cls.client = TestClient(
            cls.module.app,
            raise_server_exceptions=False,
            client=("198.51.100.44", 12345),
        )

    @classmethod
    def tearDownClass(cls):
        import logging

        cls.client.close()
        for handler in logging.getLogger().handlers[:]:
            if getattr(handler, "baseFilename", "").startswith(cls.temp.name):
                logging.getLogger().removeHandler(handler)
                handler.close()
        cls.environment.stop()
        cls.temp.cleanup()

    def test_empty_revoke_reaches_authentication(self):
        response = self.client.post("/v1/auth/revoke")
        self.assertEqual(response.status_code, 503)
        self.assertNotEqual(response.status_code, 415)

    def test_malicious_json_is_denied_without_server_error(self):
        response = self.client.post("/v1/auth/provision", json={"platform": "<script>"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "Input rejected by security policy")

    def test_health_remains_available(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertFalse(response.json()["account_auth"])
        self.assertEqual(response.headers["content-type"].split(";", 1)[0], "application/json")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_browser_can_send_supabase_bearer_token_to_provision_endpoint(self):
        response = self.client.options(
            "/v1/auth/provision",
            headers={
                "Origin": "https://syncbeats.space",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["Access-Control-Allow-Origin"],
            "https://syncbeats.space",
        )
        self.assertIn(
            "authorization",
            response.headers["Access-Control-Allow-Headers"].lower(),
        )

    def test_frontend_and_assets_are_served_with_security_headers(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Astro test frontend", page.text)
        self.assertIn("wasm-unsafe-eval", page.headers["Content-Security-Policy"])

        asset = self.client.get("/main.js")
        self.assertEqual(asset.status_code, 200)
        self.assertEqual(asset.text, "window.astroTest = true;")
        self.assertEqual(asset.headers["X-Content-Type-Options"], "nosniff")

    def test_chat_prompt_brands_assistant_and_requests_same_language(self):
        automatic = self.module._chat_system_prompt("auto")
        self.assertIn("developed by AstroSoftware", automatic)
        self.assertIn("same language and script", automatic)
        self.assertIn("Follow safety rules in every language", automatic)

        luganda = self.module._chat_system_prompt("lug")
        self.assertIn("Answer in Luganda", luganda)

        simple = self.module._chat_system_prompt("en", response_style="simple")
        self.assertIn("plain, everyday language", simple)
        technical = self.module._chat_system_prompt(
            "en",
            response_style="technical",
        )
        self.assertIn("precise technical language", technical)

    def test_auto_language_requires_configured_chat_model(self):
        body = json.dumps({
            "text": "Hola Astro",
            "language": "auto",
            "session_id": "auto-no-model",
        }).encode()
        self._clear_test_security_blocks()
        with patch.object(self.module, "chat_provider", None):
            response = self.client.post(
                "/v1/chat",
                content=body,
                headers={
                    **self._signed_chat_request("POST", "/v1/chat", body),
                    "Content-Type": "application/json",
                },
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("require a configured chat model", response.json()["detail"])

    def test_chat_rejects_unknown_response_style(self):
        body = json.dumps({
            "text": "Explain a topic",
            "language": "en",
            "response_style": "unbounded",
        }).encode()
        response = self.client.post(
            "/v1/chat",
            content=body,
            headers={
                **self._signed_chat_request("POST", "/v1/chat", body),
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_forwarded_for_is_ignored_unless_proxy_trust_is_enabled(self):
        request = Request({
            "type": "http",
            "method": "GET",
            "path": "/health",
            "headers": [(b"x-forwarded-for", b"203.0.113.99")],
            "client": ("198.51.100.44", 12345),
            "server": ("testserver", 80),
            "scheme": "http",
            "query_string": b"",
        })
        with patch.dict(os.environ, {"ASTRO_TRUST_PROXY": "0"}):
            self.assertEqual(self.module._client_subject(request), "198.51.100.44")
        with patch.dict(os.environ, {"ASTRO_TRUST_PROXY": "1"}):
            self.assertEqual(self.module._client_subject(request), "203.0.113.99")

    def _signed_chat_request(
        self,
        method,
        path,
        body=b"",
        device_id="test-chat-device",
        user_id="test-user",
    ):
        secret = "test-chat-device-secret-that-is-long-enough"
        self.module.store.put_device_credential(
            device_id,
            secret,
            user_id,
            time.time() + 3600,
            ("voice:query",),
            (),
            (),
        )
        timestamp = str(int(time.time()))
        nonce = f"NonceFor{method}Request{secrets.token_urlsafe(12)}"
        canonical = b".".join((
            timestamp.encode(),
            nonce.encode(),
            method.encode(),
            path.encode(),
            body,
        ))
        signature = hmac.new(
            secret.encode(),
            canonical,
            hashlib.sha256,
        ).hexdigest()
        return {
            "X-Astro-Device": device_id,
            "X-Astro-Timestamp": timestamp,
            "X-Astro-Nonce": nonce,
            "X-Astro-Signature": signature,
        }

    def _clear_test_security_blocks(self):
        with self.module.store._connect() as connection:
            connection.execute("DELETE FROM security_blocks")

    def test_signed_chat_persists_and_reads_device_scoped_history(self):
        self._clear_test_security_blocks()
        body = json.dumps({
            "text": "Hello Astro",
            "language": "en",
            "session_id": "test-session",
        }).encode()
        response = self.client.post(
            "/v1/chat",
            content=body,
            headers={
                **self._signed_chat_request("POST", "/v1/chat", body),
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["source"], "astro_companion")

        history_headers = self._signed_chat_request("GET", "/v1/chat/test-session")
        history = self.client.get(
            "/v1/chat/test-session",
            headers=history_headers,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()["messages"]), 2)
        self.assertEqual(history.json()["messages"][0]["text"], "Hello Astro")
        replay = self.client.get("/v1/chat/test-session", headers=history_headers)
        self.assertEqual(replay.status_code, 401)

        other_account = self.client.get(
            "/v1/chat/test-session",
            headers=self._signed_chat_request(
                "GET",
                "/v1/chat/test-session",
                device_id="other-account-device",
                user_id="other-user",
            ),
        )
        self.assertEqual(other_account.status_code, 200, other_account.text)
        self.assertEqual(other_account.json()["messages"], [])

    def test_auto_language_chat_uses_moderation_and_branding_in_prompt(self):
        body = json.dumps({
            "text": "Oli otya, Astro?",
            "language": "auto",
            "session_id": "auto-language",
            "response_style": "technical",
        }).encode()
        observed_messages = []
        observed_moderation = []

        class FakeChatProvider:
            def complete(self, messages):
                observed_messages.extend(messages)
                return "Bulungi, nkuyambe ntya?"

        class FakeModerator:
            def is_flagged(self, text):
                observed_moderation.append(text)
                return False

        self._clear_test_security_blocks()
        with (
            patch.object(self.module, "chat_provider", FakeChatProvider()),
            patch.object(self.module, "chat_moderator", FakeModerator()),
        ):
            response = self.client.post(
                "/v1/chat",
                content=body,
                headers={
                    **self._signed_chat_request("POST", "/v1/chat", body),
                    "Content-Type": "application/json",
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("AstroSoftware", observed_messages[0]["content"])
        self.assertIn("same language and script", observed_messages[0]["content"])
        self.assertIn("precise technical language", observed_messages[0]["content"])
        self.assertEqual(observed_moderation, ["Oli otya, Astro?", "Bulungi, nkuyambe ntya?"])

    def test_flagged_chat_input_is_blocked_before_provider_call(self):
        body = json.dumps({
            "text": "blocked content",
            "language": "en",
            "session_id": "blocked-input",
        }).encode()

        class FakeChatProvider:
            def complete(self, messages):
                self.called = True
                return "This must never be reached."

        class FakeModerator:
            def is_flagged(self, text):
                return True

        provider = FakeChatProvider()
        self._clear_test_security_blocks()
        with (
            patch.object(self.module, "chat_provider", provider),
            patch.object(self.module, "chat_moderator", FakeModerator()),
        ):
            response = self.client.post(
                "/v1/chat",
                content=body,
                headers={
                    **self._signed_chat_request("POST", "/v1/chat", body),
                    "Content-Type": "application/json",
                },
            )
        self.assertEqual(response.status_code, 422, response.text)
        self.assertFalse(getattr(provider, "called", False))

    def test_flagged_chat_output_is_withheld(self):
        body = json.dumps({
            "text": "Please answer.",
            "language": "en",
            "session_id": "blocked-output",
        }).encode()

        class FakeChatProvider:
            def complete(self, messages):
                return "This answer is flagged."

        class FakeModerator:
            def is_flagged(self, text):
                return text == "This answer is flagged."

        self._clear_test_security_blocks()
        with (
            patch.object(self.module, "chat_provider", FakeChatProvider()),
            patch.object(self.module, "chat_moderator", FakeModerator()),
        ):
            response = self.client.post(
                "/v1/chat",
                content=body,
                headers={
                    **self._signed_chat_request("POST", "/v1/chat", body),
                    "Content-Type": "application/json",
                },
            )
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(
            self.module.store.get_conversation("test-user", "blocked-output"),
            [],
        )

    def test_signed_chat_delete_clears_history(self):
        self._clear_test_security_blocks()
        self.module.store.append_conversation(
            "test-user",
            "delete-session",
            "user",
            "Private text",
        )
        path = "/v1/chat/delete-session"
        response = self.client.delete(
            path,
            headers=self._signed_chat_request("DELETE", path),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            self.module.store.get_conversation("test-user", "delete-session"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
