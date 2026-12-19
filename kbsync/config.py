"""Settings read from the environment, with defaults for local runs."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from kbsync.sync import ChunkingSettings

DEFAULT_BASE_URL = "https://support.optisigns.com"
DEFAULT_LOCALE = "en-us"
DEFAULT_OUTPUT_DIR = "data/articles"


@dataclass(frozen=True)
class Settings:
    base_url: str
    locale: str
    output_dir: Path
    limit: int | None
    log_level: str


@dataclass(frozen=True)
class GeminiSettings:
    api_key: str
    store_display_name: str
    chunking: ChunkingSettings
    upload_workers: int
    model: str


# Accept the brief's generic API_KEY as well as the SDK's usual names.
API_KEY_VARIABLES = ("GEMINI_API_KEY", "API_KEY", "GOOGLE_API_KEY")
DEFAULT_STORE_DISPLAY_NAME = "kbsync-help-center"
DEFAULT_CHUNK_MAX_TOKENS = 400
DEFAULT_CHUNK_OVERLAP_TOKENS = 60
DEFAULT_UPLOAD_WORKERS = 4
DEFAULT_MODEL = "gemini-3.8-flash"


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    raw_limit = env.get("SCRAPE_LIMIT", "").strip()
    return Settings(
        base_url=env.get("ZENDESK_BASE_URL", DEFAULT_BASE_URL),
        locale=env.get("ZENDESK_LOCALE", DEFAULT_LOCALE),
        output_dir=Path(env.get("OUTPUT_DIR", DEFAULT_OUTPUT_DIR)),
        limit=_positive_int(env, "SCRAPE_LIMIT", None) if raw_limit else None,
        log_level=env.get("LOG_LEVEL", "INFO").upper(),
    )


def load_gemini_settings(env: Mapping[str, str] = os.environ) -> GeminiSettings:
    api_key = next((env[name].strip() for name in API_KEY_VARIABLES if env.get(name, "").strip()), "")
    if not api_key:
        raise ValueError(f"Set one of {', '.join(API_KEY_VARIABLES)} to your Gemini API key")
    return GeminiSettings(
        api_key=api_key,
        store_display_name=env.get("GEMINI_STORE_NAME", DEFAULT_STORE_DISPLAY_NAME),
        chunking=ChunkingSettings(
            max_tokens_per_chunk=_positive_int(env, "CHUNK_MAX_TOKENS", DEFAULT_CHUNK_MAX_TOKENS),
            max_overlap_tokens=_positive_int(env, "CHUNK_OVERLAP_TOKENS", DEFAULT_CHUNK_OVERLAP_TOKENS),
        ),
        upload_workers=_positive_int(env, "UPLOAD_WORKERS", DEFAULT_UPLOAD_WORKERS),
        model=env.get("GEMINI_MODEL", DEFAULT_MODEL),
    )


def _positive_int(env: Mapping[str, str], name: str, default: int | None) -> int | None:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or int(raw) == 0:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}")
    return int(raw)
