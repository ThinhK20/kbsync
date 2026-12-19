import pytest

from kbsync.config import load_gemini_settings, load_settings


def test_scrape_defaults():
    settings = load_settings({})
    assert settings.base_url == "https://support.optisigns.com"
    assert settings.limit is None


def test_rejects_non_positive_limit():
    with pytest.raises(ValueError, match="SCRAPE_LIMIT"):
        load_settings({"SCRAPE_LIMIT": "0"})


def test_api_key_accepts_generic_api_key_variable():
    assert load_gemini_settings({"API_KEY": " k "}).api_key == "k"


def test_gemini_key_takes_precedence():
    assert load_gemini_settings({"GEMINI_API_KEY": "g", "API_KEY": "a"}).api_key == "g"


def test_missing_api_key_is_a_clear_error():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        load_gemini_settings({})


def test_chunking_defaults_and_overrides():
    defaults = load_gemini_settings({"API_KEY": "k"}).chunking
    assert defaults.label == "400/60"
    custom = load_gemini_settings({"API_KEY": "k", "CHUNK_MAX_TOKENS": "800", "CHUNK_OVERLAP_TOKENS": "100"})
    assert custom.chunking.label == "800/100"


def test_overlap_must_be_smaller_than_chunk():
    with pytest.raises(ValueError, match="overlap"):
        load_gemini_settings({"API_KEY": "k", "CHUNK_MAX_TOKENS": "100", "CHUNK_OVERLAP_TOKENS": "100"})
