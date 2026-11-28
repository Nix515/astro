from __future__ import annotations

import json
import logging
import os
from functools import lru_cache

try:
    from astro_speech import normalize as _rust_normalize
except ImportError:
    _rust_normalize = None


logger = logging.getLogger("astro.speech")
_FILLERS = {"uh", "um", "erm", "er", "ehm", "hmm"}
_PUNCTUATION = ".,?!:;\"'()[]{}"


@lru_cache(maxsize=4)
def _load_language_fillers(raw_config: str) -> dict[str, frozenset[str]]:
    try:
        config = json.loads(raw_config)
    except json.JSONDecodeError:
        logger.warning("ASTRO_SPEECH_FILLERS_JSON is invalid JSON; ignoring custom fillers")
        return {}
    if not isinstance(config, dict):
        logger.warning("ASTRO_SPEECH_FILLERS_JSON must be an object; ignoring custom fillers")
        return {}

    fillers: dict[str, frozenset[str]] = {}
    for language, tokens in config.items():
        if not isinstance(language, str) or not isinstance(tokens, list):
            continue
        language_code = language.casefold().replace("_", "-").split("-", 1)[0]
        normalized = frozenset(
            token.strip(_PUNCTUATION).casefold()
            for token in tokens
            if isinstance(token, str) and token.strip(_PUNCTUATION)
        )
        fillers[language_code] = normalized
    return fillers


def normalize_transcript(text: str, language: str = "en") -> str:
    """Remove common hesitation tokens and adjacent accidental repetitions."""
    raw_config = os.getenv("ASTRO_SPEECH_FILLERS_JSON", "{}")
    language_code = language.casefold().replace("_", "-").split("-", 1)[0]
    configured_fillers = _load_language_fillers(raw_config).get(language_code, frozenset())
    if _rust_normalize is not None:
        return _rust_normalize(text, language, sorted(configured_fillers))

    cleaned: list[str] = []
    previous_word = ""
    for token in text.split():
        word = token.strip(_PUNCTUATION).casefold()
        if word in _FILLERS or word in configured_fillers:
            continue
        if word and word == previous_word and word not in {"no", "not", "yes"}:
            continue
        cleaned.append(token)
        if word:
            previous_word = word
    return " ".join(cleaned)
