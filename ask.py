"""Ask OptiBot a question against the File Search store (the sanity check).

    python ask.py "How do I add a YouTube video?"
"""

from __future__ import annotations

import sys

from dotenv import load_dotenv
from google.genai import types

from kbsync.config import load_gemini_settings
from kbsync.gemini import GeminiStore, make_client
from kbsync.prompt import SYSTEM_PROMPT

DEFAULT_QUESTION = "How do I add a YouTube video?"


def ask(question: str) -> str:
    settings = load_gemini_settings()
    client = make_client(settings.api_key)
    store = GeminiStore.open(client, settings.store_display_name)
    response = client.models.generate_content(
        model=settings.model,
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(file_search=types.FileSearch(file_search_store_names=[store.name]))],
        ),
    )
    return _format(question, settings.model, response)


def _format(question: str, model: str, response: types.GenerateContentResponse) -> str:
    lines = [f"Q: {question}", f"(model: {model})", "", response.text or "(no answer)"]
    sources = _sources(response)
    if sources:
        lines += ["", "Retrieved from:"] + [f"  - {title}: {url}" for title, url in sources]
    return "\n".join(lines)


def _sources(response: types.GenerateContentResponse) -> list[tuple[str, str]]:
    """Unique (title, Article URL) pairs from the grounding metadata, in retrieval order."""
    candidate = (response.candidates or [None])[0]
    metadata = getattr(candidate, "grounding_metadata", None)
    seen: dict[str, str] = {}
    for chunk in getattr(metadata, "grounding_chunks", None) or []:
        context = chunk.retrieved_context
        if context is None:
            continue
        custom = {m.key: m.string_value for m in context.custom_metadata or [] if m.key}
        url = custom.get("url") or context.uri or ""
        seen.setdefault(url, context.title or "")
    return [(title, url) for url, title in seen.items()]


if __name__ == "__main__":
    # Answers quote UI symbols (e.g. "⋮") that the Windows console codepage cannot encode.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv()
    print(ask(" ".join(sys.argv[1:]) or DEFAULT_QUESTION))
