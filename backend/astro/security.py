from __future__ import annotations

import base64
import math
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit


_MATH_ONLY = re.compile(r"^[\d\s+\-*/().,%×÷:]+$")
_BINARY_RUN = re.compile(r"(?<![01])[01]{16,}(?![01])")
_HEX_RUN = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32,}(?![0-9a-fA-F])")

_CODE_PATTERNS = (
    re.compile(r"\b(?:select|insert|update|delete|drop|alter|create|union|exec|execute)\b.{0,80}\b(?:from|into|table|where|values)\b", re.I),
    re.compile(r"(?:--|;\s*(?:drop|delete|insert|update)|'\s*(?:or|and)\s*.+(?:=|--)|'\s*;)", re.I),
    re.compile(r"<\s*(?:script|iframe|object|embed|svg)|javascript\s*:|data\s*:\s*text/html", re.I),
    re.compile(r"\b(?:import|require|include|eval|exec|compile|open|subprocess|os\.system|powershell|cmd\.exe|bash|sh)\b", re.I),
    re.compile(r"(?:\bdef\s+\w+\s*\(|\bclass\s+\w+\s*[:({]|\b(function|public|private|protected|async)\b\s+\w+|=>\s*\{|\}\s*else\s*\{|#!\/.*(?:python|sh|bash))", re.I),
    re.compile(r"(?:\b(?:for|while)\s*\([^)]*\)|\b(?:for|while)\s+\w+\s+in\s+|\b(?:var|let|const)\s+\w+\s*=|\b(?:int|str|float|bool|double|char|long)\s+\w+\s*[=;(])", re.I),
    re.compile(r"(?:\{[\s\S]*[\"'][\w_-]+[\"']\s*:|\[[\"'][^\]]+[\"']\]|\$\{[^}]+\}|<\?[\s\S]*\?>)", re.I),
)


@dataclass(frozen=True)
class InputDecision:
    allowed: bool
    reason: str = ""


def inspect_text(value: str) -> InputDecision:
    if not isinstance(value, str):
        return InputDecision(False, "non_text_input")
    if "\x00" in value:
        return InputDecision(False, "null_byte")
    if len(value) > 4000:
        return InputDecision(False, "oversized_input")

    stripped = value.strip()
    if not stripped:
        return InputDecision(True)

    if _BINARY_RUN.search(stripped):
        return InputDecision(False, "binary_code")

    if _MATH_ONLY.fullmatch(stripped):
        return InputDecision(True)

    if _HEX_RUN.search(stripped):
        return InputDecision(False, "encoded_hex_code")

    # Reject dense Base64-like payloads, while preserving ordinary words and translations.
    compact = re.sub(r"\s+", "", stripped)
    if len(compact) >= 32 and re.fullmatch(r"[A-Za-z0-9+/=_-]+", compact):
        try:
            decoded = base64.b64decode(compact + "=" * (-len(compact) % 4), validate=True)
            printable = sum(byte in (9, 10, 13) or 32 <= byte < 127 for byte in decoded)
            if decoded and printable / len(decoded) >= 0.80:
                return InputDecision(False, "encoded_payload")
        except Exception:
            pass

    for pattern in _CODE_PATTERNS:
        if pattern.search(stripped):
            return InputDecision(False, "code_or_injection_pattern")

    control_chars = sum(unicodedata_category(ch) == "Cc" for ch in stripped)
    if control_chars:
        return InputDecision(False, "control_characters")
    return InputDecision(True)


def unicodedata_category(character: str) -> str:
    import unicodedata
    return unicodedata.category(character)


def inspect_value(value: object, path: str = "input") -> InputDecision:
    return _inspect_value(value, path, depth=0, budget=[1000])


def _inspect_value(value: object, path: str, depth: int, budget: list[int]) -> InputDecision:
    if depth > 12:
        return InputDecision(False, f"{path}:too_deep")
    budget[0] -= 1
    if budget[0] < 0:
        return InputDecision(False, f"{path}:too_many_values")
    if isinstance(value, dict):
        if len(value) > 100:
            return InputDecision(False, f"{path}:too_many_fields")
        for key, item in value.items():
            decision = inspect_text(str(key))
            if not decision.allowed:
                return decision
            decision = _inspect_value(item, f"{path}.{key}", depth + 1, budget)
            if not decision.allowed:
                return decision
        return InputDecision(True)
    if isinstance(value, list):
        if len(value) > 100:
            return InputDecision(False, f"{path}:too_many_items")
        for index, item in enumerate(value):
            decision = _inspect_value(item, f"{path}.{index}", depth + 1, budget)
            if not decision.allowed:
                return decision
        return InputDecision(True)
    if isinstance(value, (str, int, float, bool)):
        return inspect_text(str(value))
    if value is None:
        return InputDecision(True)
    return InputDecision(False, f"{path}:unsupported_value")


def inspect_output(value: object) -> InputDecision:
    if not isinstance(value, dict):
        return InputDecision(False, "output_not_object")
    if not set(value).issubset({"answer", "results", "source", "_source"}):
        return InputDecision(False, "unexpected_output_field")

    answer = value.get("answer")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 8000:
        return InputDecision(False, "invalid_answer")
    decision = inspect_text(answer)
    if not decision.allowed:
        return InputDecision(False, f"unsafe_answer:{decision.reason}")

    for field in ("source", "_source"):
        source = value.get(field)
        if source is not None and (not isinstance(source, str) or len(source) > 40):
            return InputDecision(False, "invalid_output_source")

    results = value.get("results", [])
    if not isinstance(results, list) or len(results) > 5:
        return InputDecision(False, "invalid_output_results")
    for result in results:
        if not isinstance(result, dict) or set(result) != {"title", "link", "snippet"}:
            return InputDecision(False, "invalid_search_result")
        title, link, snippet = result["title"], result["link"], result["snippet"]
        if (
            not isinstance(title, str) or len(title) > 500
            or not isinstance(link, str) or len(link) > 2048
            or not isinstance(snippet, str) or len(snippet) > 2000
        ):
            return InputDecision(False, "invalid_search_result_field")
        parsed = urlsplit(link)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
            return InputDecision(False, "unsafe_search_result_url")
        for field_value in (title, link, snippet):
            decision = inspect_text(field_value)
            if not decision.allowed:
                return InputDecision(False, f"unsafe_search_result:{decision.reason}")
    return InputDecision(True)


def inspect_device_output(value: object) -> InputDecision:
    if not isinstance(value, dict):
        return InputDecision(False, "device_output_not_object")
    return inspect_value(value, "device_output")


def entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for character in value:
        counts[character] = counts.get(character, 0) + 1
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())
