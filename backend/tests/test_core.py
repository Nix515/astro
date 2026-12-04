from io import BytesIO
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from astro.lookup import LookupService
from astro.providers import (
    GoogleCustomSearch,
    GoogleTranslator,
    OpenAICompatibleChat,
    OpenAICompatibleModerator,
    validate_google_endpoint,
    validate_supabase_endpoint,
)
from astro.speech import normalize_transcript
from astro.store import SQLiteStore
from astro.supabase_store import SupabaseStore


class FakeRemote:
    def __init__(self, value=None):
        self.value = value
        self.reads = 0
        self.writes = []
        self.write_error = None

    def get(self, key):
        self.reads += 1
        return self.value

    def put(self, key, payload):
        if self.write_error:
            raise self.write_error
        self.writes.append((key, payload))


class FakeScraper:
    def __init__(self, value):
        self.value = value
        self.reads = 0

    def fetch(self, query):
        self.reads += 1
        return self.value


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = SQLiteStore(Path(self.temp_dir.name) / "astro.db")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_sqlite_hit_short_circuits_upstream(self):
        payload = {"answer": "local"}
        self.store.put("hello astro", payload)
        remote = FakeRemote({"answer": "cloud"})
        scraper = FakeScraper({"answer": "web"})

        result, source = LookupService(self.store, remote, scraper).lookup(" Hello   Astro ")

        self.assertEqual((result, source), (payload, "sqlite"))
        self.assertEqual(remote.reads, 0)
        self.assertEqual(scraper.reads, 0)

    def test_supabase_hit_is_cached_locally(self):
        payload = {"answer": "cloud"}
        service = LookupService(self.store, FakeRemote(payload))

        result, source = service.lookup("hello")

        self.assertEqual((result, source), (payload, "supabase"))
        self.assertEqual(self.store.get("hello"), payload)

    def test_unsafe_remote_answer_is_not_cached_or_returned(self):
        remote = FakeRemote({"answer": "def injected(): return 1"})
        service = LookupService(self.store, remote)

        result, source = service.lookup("hello")

        self.assertIsNone(result)
        self.assertEqual(source, "miss")
        self.assertIsNone(self.store.get("hello"))

    def test_unsafe_scraper_answer_is_not_cached_or_synced(self):
        remote = FakeRemote()
        scraper = FakeScraper({"answer": "<script>alert(1)</script>"})
        service = LookupService(self.store, remote, scraper)

        result, source = service.lookup("hello")

        self.assertIsNone(result)
        self.assertEqual(source, "miss")
        self.assertIsNone(self.store.get("hello"))
        self.assertEqual(remote.writes, [])

    def test_scraper_result_is_cached_and_written_upstream(self):
        payload = {"answer": "fresh", "source": "scraper"}
        remote = FakeRemote()
        service = LookupService(self.store, remote, FakeScraper(payload))

        result, source = service.lookup("fresh answer")

        self.assertEqual((result, source), (payload, "scraper"))
        self.assertEqual(self.store.get("fresh answer"), payload)
        self.assertEqual(remote.writes, [("fresh answer", payload)])

    def test_google_search_results_are_cached_with_provider_source(self):
        payload = {
            "answer": "A short result.",
            "results": [{"title": "Result", "link": "https://example.org", "snippet": "A short result."}],
            "_source": "google_search",
        }
        service = LookupService(self.store, scraper=FakeScraper(payload))

        result, source = service.lookup("regional question")

        self.assertEqual(source, "google_search")
        self.assertEqual(result["answer"], "A short result.")
        self.assertNotIn("_source", self.store.get("regional question"))

    def test_google_custom_search_parses_result_snippets(self):
        response = BytesIO(
            b'{"items":[{"title":"Answer","link":"https://example.org",'
            b'"snippet":"A useful result."}]}'
        )
        with patch("astro.providers._open_google_request", return_value=response):
            result = GoogleCustomSearch("test-key", "test-engine").fetch("query")

        self.assertEqual(result["answer"], "A useful result.")
        self.assertEqual(result["results"][0]["title"], "Answer")
        self.assertEqual(result["_source"], "google_search")

    def test_google_translator_decodes_returned_text(self):
        response = BytesIO(
            b'{"data":{"translations":[{"translatedText":"Oli &amp; otya"}]}}'
        )
        with patch("astro.providers._open_google_request", return_value=response):
            result = GoogleTranslator("test-key").translate("Hello", "en", "lg")

        self.assertEqual(result, "Oli & otya")

    def test_chat_provider_requires_allowlisted_https_endpoint(self):
        OpenAICompatibleChat(
            "https://api.example.org/v1/chat/completions",
            "test-key",
            "test-model",
            {"api.example.org"},
        )
        with self.assertRaises(ValueError):
            OpenAICompatibleChat(
                "http://api.example.org/v1/chat/completions",
                "test-key",
                "test-model",
                {"api.example.org"},
            )
        with self.assertRaises(ValueError):
            OpenAICompatibleChat(
                "https://attacker.example/v1/chat/completions",
                "test-key",
                "test-model",
                {"api.example.org"},
            )
        with self.assertRaises(ValueError):
            OpenAICompatibleChat(
                "https://api.example.org:8443/v1/chat/completions",
                "test-key",
                "test-model",
                {"api.example.org"},
            )

    def test_chat_provider_decodes_first_assistant_message(self):
        response = BytesIO(
            b'{"choices":[{"message":{"content":"I am happy to help."}}]}'
        )
        provider = OpenAICompatibleChat(
            "https://api.example.org/v1/chat/completions",
            "test-key",
            "test-model",
            {"api.example.org"},
        )
        with patch("astro.providers.build_opener") as opener:
            opened = opener.return_value.open.return_value
            opened.__enter__.return_value.read.return_value = response.read()
            answer = provider.complete([
                {"role": "system", "content": "Be kind."},
                {"role": "user", "content": "Hello"},
            ])
        self.assertEqual(answer, "I am happy to help.")

    def test_moderator_requires_allowlisted_https_and_reads_flagged_decision(self):
        with self.assertRaises(ValueError):
            OpenAICompatibleModerator(
                "http://moderation.example/v1/moderations",
                "test-key",
                "moderation-model",
                {"moderation.example"},
            )

        moderator = OpenAICompatibleModerator(
            "https://moderation.example/v1/moderations",
            "test-key",
            "moderation-model",
            {"moderation.example"},
        )
        response = BytesIO(b'{"results":[{"flagged":true}]}')
        with patch("astro.providers.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value.read.return_value = response.read()
            self.assertTrue(moderator.is_flagged("unsafe request"))

    def test_external_provider_endpoints_are_allowlisted(self):
        validate_google_endpoint("https://www.googleapis.com/customsearch/v1")
        with self.assertRaises(ValueError):
            validate_google_endpoint("https://attacker.example/search")
        with self.assertRaises(ValueError):
            validate_google_endpoint("http://www.googleapis.com/customsearch/v1")

    def test_supabase_endpoint_is_restricted_to_https_project_origins(self):
        validate_supabase_endpoint("https://project.supabase.co")
        validate_supabase_endpoint("https://db.example.org", {"db.example.org"})
        with self.assertRaises(ValueError):
            validate_supabase_endpoint("http://project.supabase.co")
        with self.assertRaises(ValueError):
            validate_supabase_endpoint("https://attacker.example")
        with self.assertRaises(ValueError):
            validate_supabase_endpoint("https://project.supabase.co/redirect")

    def test_supabase_store_uses_server_credentials_and_atomic_rpcs(self):
        requests = []

        def respond(request):
            requests.append(request)
            result = request.url.path.rsplit("/", 1)[-1] == "astro_check_rate_limit"
            return httpx.Response(200, json=result, request=request)

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            store = SupabaseStore(
                "https://project.supabase.co",
                "server-only-test-key",
                client=client,
            )
            self.assertTrue(store.check_rate_limit("chat:user", limit=20))
            self.assertFalse(store.claim_nonce("device", "nonce"))

        self.assertEqual(
            [request.url.path.rsplit("/", 1)[-1] for request in requests],
            ["astro_check_rate_limit", "astro_claim_nonce"],
        )
        self.assertTrue(all(request.method == "POST" for request in requests))
        self.assertTrue(all(
            request.headers["Authorization"] == "Bearer server-only-test-key"
            for request in requests
        ))

    def test_failed_scraper_sync_is_retried_on_local_hit(self):
        payload = {"answer": "fresh", "source": "scraper"}
        remote = FakeRemote()
        remote.write_error = OSError("temporary outage")
        service = LookupService(self.store, remote, FakeScraper(payload))

        result, source = service.lookup("fresh answer")

        self.assertEqual((result, source), (payload, "scraper"))
        self.assertEqual(self.store.get_queued_knowledge_sync("fresh answer"), payload)

        remote.write_error = None
        result, source = service.lookup("fresh answer")

        self.assertEqual((result, source), (payload, "sqlite"))
        self.assertEqual(remote.writes, [("fresh answer", payload)])
        self.assertIsNone(self.store.get_queued_knowledge_sync("fresh answer"))

    def test_speech_cleanup_preserves_negation(self):
        self.assertEqual(
            normalize_transcript("Um, I I do not not know."),
            "I do not not know.",
        )

    def test_speech_cleanup_uses_configured_language_fillers(self):
        config = '{"lug": ["regionalfiller"]}'
        with patch.dict("os.environ", {"ASTRO_SPEECH_FILLERS_JSON": config}):
            self.assertEqual(
                normalize_transcript("regionalfiller nkola", "lug-UG"),
                "nkola",
            )
            self.assertEqual(
                normalize_transcript("regionalfiller nkola", "en"),
                "regionalfiller nkola",
            )

    def test_conversation_memory_is_scoped_to_device_and_session(self):
        self.store.append_conversation("device-1", "main", "user", "Hello")
        self.store.append_conversation("device-1", "main", "assistant", "Hi")

        self.assertEqual(
            self.store.get_conversation("device-1", "main"),
            [
                {"role": "user", "text": "Hello"},
                {"role": "assistant", "text": "Hi"},
            ],
        )
        self.assertEqual(self.store.get_conversation("device-2", "main"), [])

        self.store.clear_conversation("device-1", "main")
        self.assertEqual(self.store.get_conversation("device-1", "main"), [])

    def test_conversation_memory_keeps_only_most_recent_100_messages(self):
        for index in range(105):
            self.store.append_conversation(
                "device-1",
                "main",
                "user",
                f"message-{index}",
            )

        history = self.store.get_conversation("device-1", "main", limit=100)
        self.assertEqual(len(history), 100)
        self.assertEqual(history[0]["text"], "message-5")
        self.assertEqual(history[-1]["text"], "message-104")

    def test_expired_conversation_messages_are_removed_on_store_startup(self):
        with self.store._connect() as connection:
            connection.execute(
                "INSERT INTO conversation_messages "
                "(subject, session_id, role, text, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                ("device-1", "main", "user", "old message", time.time() - 31 * 86400),
            )

        reopened_store = SQLiteStore(self.store.path)

        self.assertEqual(reopened_store.get_conversation("device-1", "main"), [])


if __name__ == "__main__":
    unittest.main()
