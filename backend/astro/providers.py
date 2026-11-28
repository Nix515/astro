from __future__ import annotations

import html
import json
import logging
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


logger = logging.getLogger("astro.providers")
_GOOGLE_API_HOSTS = {"www.googleapis.com", "translation.googleapis.com"}


def validate_google_endpoint(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in _GOOGLE_API_HOSTS or parsed.username:
        raise ValueError("External provider endpoint is not allowlisted")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request: Request, file: Any, code: int, msg: str,
                         headers: Any, new_url: str) -> None:
        return None


def _open_google_request(request: Request):
    validate_google_endpoint(request.full_url)
    return build_opener(_NoRedirect()).open(request, timeout=5)


def validate_supabase_endpoint(url: str, extra_hosts: set[str] | None = None) -> None:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").casefold()
    allowed_extra_hosts = {item.casefold() for item in (extra_hosts or set())}
    is_supabase = host.endswith(".supabase.co")
    if (
        parsed.scheme != "https"
        or not host
        or not (is_supabase or host in allowed_extra_hosts)
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or parsed.port not in {None, 443}
    ):
        raise ValueError("Supabase endpoint must be an allowlisted HTTPS project origin")


def open_supabase_user(url: str, anon_key: str, access_token: str):
    validate_supabase_endpoint(url)
    request = Request(
        f"{url.rstrip('/')}/auth/v1/user",
        headers={"apikey": anon_key, "Authorization": f"Bearer {access_token}"},
    )
    return build_opener(_NoRedirect()).open(request, timeout=5)


class GoogleCustomSearch:
    def __init__(self, api_key: str, search_engine_id: str) -> None:
        self.api_key = api_key
        self.search_engine_id = search_engine_id

    def fetch(self, query: str) -> dict[str, Any] | None:
        params = urlencode({
            "key": self.api_key,
            "cx": self.search_engine_id,
            "q": query,
            "num": 5,
        })
        request = Request(f"https://www.googleapis.com/customsearch/v1?{params}")
        try:
            with _open_google_request(request) as response:
                data = json.loads(response.read(1_000_000))
        except (HTTPError, URLError, TimeoutError, ValueError) as error:
            logger.warning("Google Search request failed (%s)", type(error).__name__)
            return None

        results = [
            {
                "title": item.get("title", ""),
                "link": item.get("link", ""),
                "snippet": item.get("snippet", ""),
            }
            for item in data.get("items", [])
            if isinstance(item, dict)
        ]
        if not results:
            return None
        return {
            "answer": " ".join(item["snippet"] for item in results if item["snippet"]),
            "results": results,
            "_source": "google_search",
        }


class GoogleTranslator:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def translate(self, text: str, source: str, target: str) -> str:
        url = "https://translation.googleapis.com/language/translate/v2?" + urlencode(
            {"key": self.api_key}
        )
        body = json.dumps({
            "q": text,
            "source": source,
            "target": target,
            "format": "text",
        }).encode("utf-8")
        request = Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with _open_google_request(request) as response:
                data = json.loads(response.read(1_000_000))
            translated = data["data"]["translations"][0]["translatedText"]
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError) as error:
            raise RuntimeError(f"Google Translate request failed ({type(error).__name__})") from error
        return html.unescape(translated)


def configured_google_search() -> GoogleCustomSearch | None:
    api_key = os.getenv("GOOGLE_SEARCH_API_KEY", "").strip()
    search_engine_id = os.getenv("GOOGLE_SEARCH_ENGINE_ID", "").strip()
    if not api_key or not search_engine_id:
        return None
    return GoogleCustomSearch(api_key, search_engine_id)


def configured_google_translator() -> GoogleTranslator | None:
    api_key = os.getenv("GOOGLE_TRANSLATE_API_KEY", "").strip()
    return GoogleTranslator(api_key) if api_key else None


def configured_language_codes() -> dict[str, str]:
    raw = os.getenv("ASTRO_LANGUAGE_CODES_JSON", '{"lug":"lg"}')
    try:
        config = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("ASTRO_LANGUAGE_CODES_JSON is invalid JSON")
        return {}
    if not isinstance(config, dict):
        logger.warning("ASTRO_LANGUAGE_CODES_JSON must be an object")
        return {}
    return {
        source.casefold().split("-", 1)[0]: target
        for source, target in config.items()
        if isinstance(source, str)
        and isinstance(target, str)
        and source.strip()
        and target.strip()
    }


class OpenAICompatibleChat:
    def __init__(self, endpoint: str, api_key: str, model: str,
                 allowed_hosts: set[str]) -> None:
        parsed = urlsplit(endpoint)
        host = (parsed.hostname or "").casefold()
        if (
            parsed.scheme != "https"
            or not host
            or host not in {item.casefold() for item in allowed_hosts}
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 443}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Chat provider endpoint must be HTTPS and allowlisted")
        self.endpoint = endpoint.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.allowed_hosts = {item.casefold() for item in allowed_hosts}

    def complete(self, messages: list[dict[str, str]], temperature: float = 0.7) -> str:
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": max(0.0, min(1.0, temperature)),
            "max_tokens": 1200,
        }).encode("utf-8")
        request = Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        parsed = urlsplit(request.full_url)
        if parsed.scheme != "https" or (parsed.hostname or "").casefold() not in self.allowed_hosts:
            raise ValueError("Chat provider redirect or host change is forbidden")
        try:
            with build_opener(_NoRedirect()).open(request, timeout=20) as response:
                data = json.loads(response.read(2_000_000))
            answer = data["choices"][0]["message"]["content"]
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError) as error:
            raise RuntimeError(f"Chat provider request failed ({type(error).__name__})") from error
        if not isinstance(answer, str) or not answer.strip():
            raise RuntimeError("Chat provider returned no text")
        return answer.strip()


class OpenAICompatibleModerator:
    def __init__(
        self,
        endpoint: str,
        api_key: str,
        model: str,
        allowed_hosts: set[str],
    ) -> None:
        parsed = urlsplit(endpoint)
        host = (parsed.hostname or "").casefold()
        if (
            parsed.scheme != "https"
            or not host
            or host not in {item.casefold() for item in allowed_hosts}
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 443}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Moderation endpoint must be HTTPS and allowlisted")
        self.endpoint = endpoint
        self.api_key = api_key
        self.model = model
        self.allowed_hosts = {item.casefold() for item in allowed_hosts}

    def is_flagged(self, text: str) -> bool:
        body = json.dumps({"model": self.model, "input": text}).encode("utf-8")
        request = Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        parsed = urlsplit(request.full_url)
        if parsed.scheme != "https" or (parsed.hostname or "").casefold() not in self.allowed_hosts:
            raise ValueError("Moderation endpoint redirect or host change is forbidden")
        try:
            with build_opener(_NoRedirect()).open(request, timeout=10) as response:
                data = json.loads(response.read(1_000_000))
            flagged = data["results"][0]["flagged"]
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError, IndexError, TypeError) as error:
            raise RuntimeError(
                f"Content moderation request failed ({type(error).__name__})"
            ) from error
        if not isinstance(flagged, bool):
            raise RuntimeError("Content moderation returned an invalid decision")
        return flagged


def configured_chat_provider() -> OpenAICompatibleChat | None:
    endpoint = os.getenv("ASTRO_CHAT_ENDPOINT", "").strip()
    api_key = os.getenv("ASTRO_CHAT_API_KEY", "").strip()
    model = os.getenv("ASTRO_CHAT_MODEL", "").strip()
    hosts = {
        host.strip().casefold()
        for host in os.getenv("ASTRO_CHAT_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }
    if not endpoint:
        return None
    if not api_key or not model or not hosts:
        raise RuntimeError(
            "ASTRO_CHAT_ENDPOINT, ASTRO_CHAT_API_KEY, ASTRO_CHAT_MODEL, "
            "and ASTRO_CHAT_ALLOWED_HOSTS must all be configured"
        )
    return OpenAICompatibleChat(endpoint, api_key, model, hosts)


def configured_chat_moderator() -> OpenAICompatibleModerator | None:
    endpoint = os.getenv("ASTRO_CHAT_MODERATION_ENDPOINT", "").strip()
    api_key = os.getenv("ASTRO_CHAT_MODERATION_API_KEY", "").strip()
    model = os.getenv(
        "ASTRO_CHAT_MODERATION_MODEL",
        "omni-moderation-latest",
    ).strip()
    hosts = {
        host.strip().casefold()
        for host in os.getenv("ASTRO_CHAT_MODERATION_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    }
    if not endpoint:
        return None
    if not api_key or not model or not hosts:
        raise RuntimeError(
            "ASTRO_CHAT_MODERATION_ENDPOINT, ASTRO_CHAT_MODERATION_API_KEY, "
            "and ASTRO_CHAT_MODERATION_ALLOWED_HOSTS must be configured together"
        )
    return OpenAICompatibleModerator(endpoint, api_key, model, hosts)