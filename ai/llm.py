"""LLM JSON client via OpenRouter (reads OPEN_ROUTER_KEY or OPENROUTER_API_KEY from env/.env).

The model NEVER calculates financial outputs: it translates natural-language questions into typed engine
actions and explains verified engine facts using {{F#}} placeholders.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
_KEY_NAMES = ("OPEN_ROUTER_KEY", "OPENROUTER_API_KEY")


class LLMError(RuntimeError):
    pass


def _setting(name: str) -> str | None:
    """A non-secret setting from the environment or, failing that, from .env (e.g. AI_MODEL)."""
    val = os.environ.get(name)
    if val:
        return val
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].split("#", 1)[0].strip().strip('"').strip("'") or None
    return None


def _key() -> str:
    for name in _KEY_NAMES:
        k = os.environ.get(name)
        if k:
            return k.strip()
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for raw_line in env.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            for name in _KEY_NAMES:
                if line.startswith(f"{name}="):
                    val = line.split("=", 1)[1].split("#", 1)[0].strip().strip('"').strip("'")
                    if val:
                        return val
    raise LLMError("Missing OPEN_ROUTER_KEY / OPENROUTER_API_KEY (environment variable or .env file)")


def available() -> bool:
    try:
        _key()
        return True
    except LLMError:
        return False


def call_json(system: str, user: str, schema: dict, name: str, model: str | None = None,
              max_tokens: int = 1500, timeout: float = 60.0) -> tuple[dict, dict]:
    """Request schema-conforming JSON from OpenRouter. Returns (parsed_data, usage)."""
    body = {
        "model": model or _setting("AI_MODEL") or DEFAULT_MODEL,
        "max_tokens": max_tokens + 3000,
        "reasoning": {"effort": "low"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
    }
    try:
        r = httpx.post(URL, json=body, timeout=timeout, headers={"Authorization": f"Bearer {_key()}"})
    except httpx.HTTPError as e:
        raise LLMError(f"Network error: {e}") from e
    if r.status_code != 200:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:300]}")
    try:
        d = r.json()
        content = d["choices"][0]["message"]["content"]
        return json.loads(content), {"model": d.get("model"), **(d.get("usage") or {})}
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as e:
        raise LLMError("Invalid LLM response") from e


# Languages the interface offers. The model writes in any of them; sentences the code writes itself
# (engine descriptions, facts, the glossary) exist in English and Italian, so German and French read English there.
LANGUAGES = {"en": "ENGLISH", "it": "ITALIANO", "de": "DEUTSCH", "fr": "FRANÇAIS"}
LANG_PATTERN = "^(en|it|de|fr)$"


def language_name(lang: str) -> str:
    return LANGUAGES.get(lang, "ENGLISH")


def written_lang(lang: str) -> str:
    """The language of the sentences written by the code for this interface language."""
    return "it" if lang == "it" else "en"
