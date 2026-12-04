from __future__ import annotations

import html
import logging
import os
import threading
import time
from html.parser import HTMLParser
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .providers import GoogleCustomSearch, configured_google_search
from .security import inspect_output
logger = logging.getLogger("astro.lookup")


class KnowledgeStore(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...
    def put(self, key: str, payload: dict[str, Any]) -> None: ...
    def delete_knowledge(self, key: str) -> None: ...
    def queue_knowledge_sync(self, key: str, payload: dict[str, Any]) -> None: ...
    def get_queued_knowledge_sync(self, key: str) -> dict[str, Any] | None: ...
    def clear_queued_knowledge_sync(self, key: str) -> None: ...


class RemoteKnowledge(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...
    def put(self, key: str, payload: dict[str, Any]) -> None: ...


class Scraper(Protocol):
    def fetch(self, query: str) -> dict[str, Any] | None: ...


class SupabaseKnowledge:
    def __init__(self, url: str, api_key: str, table: str = "astro_knowledge") -> None:
        self.base_url = url.rstrip("/") + f"/rest/v1/{table}"
        self.api_key = api_key

    def _request(self, request: Request) -> bytes:
        request.add_header("apikey", self.api_key)
        request.add_header("Authorization", f"Bearer {self.api_key}")
        request.add_header("Content-Type", "application/json")
        with build_opener(_NoRedirect()).open(request, timeout=3) as response:
            return response.read()

    def get(self, key: str) -> dict[str, Any] | None:
        request = Request(f"{self.base_url}?key=eq.{quote(key)}&select=payload&limit=1")
        try:
            import json

            rows = json.loads(self._request(request))
        except (HTTPError, URLError, TimeoutError, ValueError):
            logger.exception("Supabase knowledge read failed")
            return None
        return rows[0]["payload"] if rows else None

    def put(self, key: str, payload: dict[str, Any]) -> None:
        import json

        request = Request(
            self.base_url,
            data=json.dumps({"key": key, "payload": payload}).encode("utf-8"),
            method="POST",
            headers={"Prefer": "resolution=merge-duplicates"},
        )
        try:
            self._request(request)
        except (HTTPError, URLError, TimeoutError):
            logger.exception("Supabase knowledge write failed")
            raise


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request: Request, file: Any, code: int, msg: str,
                         headers: Any, new_url: str) -> None:
        return None


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._blocked = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "nav", "footer", "header"}:
            self._blocked += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "nav", "footer", "header"} and self._blocked:
            self._blocked -= 1

    def handle_data(self, data: str) -> None:
        if not self._blocked and data.strip():
            self.parts.append(data.strip())


class AllowlistedScraper:
    """Fetches a configured search page; redirects and non-allowlisted hosts are denied."""

    def __init__(self, url_template: str, allowed_hosts: set[str],
                 minimum_interval: float = 1.0) -> None:
        parsed = urlsplit(url_template.replace("{query}", "test"))
        if parsed.scheme != "https" or not parsed.hostname or parsed.hostname not in allowed_hosts:
            raise ValueError("Scraper URL must be HTTPS and its host must be allowlisted")
        self.url_template = url_template
        self._opener = build_opener(_NoRedirect())
        self._minimum_interval = minimum_interval
        self._last_request = 0.0
        self._lock = threading.Lock()

    def fetch(self, query: str) -> dict[str, Any] | None:
        with self._lock:
            wait = self._minimum_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            url = self.url_template.replace("{query}", quote(query))
            self._last_request = time.monotonic()
            try:
                request = Request(url, headers={"User-Agent": "AstroAssistant/0.1"})
                with self._opener.open(request, timeout=5) as response:
                    body = response.read(1_000_000).decode("utf-8", errors="replace")
            except (HTTPError, URLError, TimeoutError):
                logger.exception("Configured scraper request failed")
                return None

        parser = _TextExtractor()
        parser.feed(body)
        answer = " ".join(html.unescape(part) for part in parser.parts)
        if not answer:
            return None
        return {"answer": answer[:8000], "source": "scraper"}


def canonical_key(query: str) -> str:
    return " ".join(query.casefold().split())


class LookupService:
    def __init__(self, local: KnowledgeStore, remote: RemoteKnowledge | None = None,
                 scraper: Scraper | None = None) -> None:
        self.local = local
        self.remote = remote
        self.scraper = scraper
        self._scrape_lock = threading.Lock()

    def lookup(self, query: str, *, allow_search: bool = True) -> tuple[dict[str, Any] | None, str]:
        key = canonical_key(query)
        cached = self.local.get(key)
        if cached is not None:
            if inspect_output(cached).allowed:
                self._sync_pending(key)
                return cached, "sqlite"
            logger.warning("Discarding invalid cached knowledge for key %s", key)
            self.local.delete_knowledge(key)

        if self.remote is not None:
            payload = self.remote.get(key)
            if payload is not None:
                if inspect_output(payload).allowed:
                    self.local.put(key, payload)
                    return payload, "supabase"
                logger.warning("Discarding invalid remote knowledge for key %s", key)

        if allow_search and self.scraper is not None:
            # Recheck after waiting: another request may have populated the cache.
            with self._scrape_lock:
                cached = self.local.get(key)
                if cached is not None:
                    return cached, "sqlite"
                fetched = self.scraper.fetch(query)
            if fetched is not None and inspect_output(fetched).allowed:
                payload = dict(fetched)
                source = payload.pop("_source", "scraper")
                self.local.put(key, payload)
                if self.remote is not None:
                    self.local.queue_knowledge_sync(key, payload)
                    self._sync_pending(key)
                return payload, source
            if fetched is not None:
                logger.warning("Discarding invalid search result for key %s", key)
        return None, "miss"

    def remember(self, query: str, payload: dict[str, Any]) -> None:
        decision = inspect_output(payload)
        if not decision.allowed:
            raise ValueError(f"Refusing unsafe knowledge output: {decision.reason}")
        key = canonical_key(query)
        self.local.put(key, payload)
        if self.remote is not None:
            self.local.queue_knowledge_sync(key, payload)
            self._sync_pending(key)

    def _sync_pending(self, key: str) -> None:
        if self.remote is None:
            return
        payload = self.local.get_queued_knowledge_sync(key)
        if payload is None:
            return
        try:
            self.remote.put(key, payload)
        except Exception:
            logger.exception("Queued knowledge synchronization failed")
            return
        self.local.clear_queued_knowledge_sync(key)


def configured_scraper() -> AllowlistedScraper | None:
    template = os.getenv("ASTRO_SCRAPER_URL_TEMPLATE")
    hosts = {host.strip().lower() for host in os.getenv("ASTRO_SCRAPER_ALLOWED_HOSTS", "").split(",") if host.strip()}
    providers: list[Scraper] = []
    google = configured_google_search()
    if google is not None:
        providers.append(google)
    if template:
        providers.append(AllowlistedScraper(template, hosts))
    if not providers:
        return None
    return _SearchFallback(providers)


class _SearchFallback:
    def __init__(self, providers: list[Scraper]) -> None:
        self.providers = providers

    def fetch(self, query: str) -> dict[str, Any] | None:
        for provider in self.providers:
            result = provider.fetch(query)
            if result is not None:
                return result
        return None
