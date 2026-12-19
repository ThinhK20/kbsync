"""Gemini File Search store adapter: the only module that talks to the Gemini API."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from kbsync.sync import ChunkingSettings, RemoteDocument

log = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS = 2
OPERATION_TIMEOUT_SECONDS = 300
LIST_PAGE_SIZE = 20
MAX_DISPLAY_NAME = 512
RETRY_ATTEMPTS = 5
RETRY_STATUSES = [408, 429, 500, 502, 503, 504]
MARKDOWN_MIME_TYPE = "text/markdown"


class GeminiStoreError(RuntimeError):
    """A File Search operation failed or did not finish in time."""


def make_client(api_key: str) -> genai.Client:
    retry = types.HttpRetryOptions(attempts=RETRY_ATTEMPTS, http_status_codes=RETRY_STATUSES)
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(retry_options=retry))


class GeminiStore:
    def __init__(self, client: genai.Client, store_name: str):
        self._client = client
        self.name = store_name

    @classmethod
    def open(cls, client: genai.Client, display_name: str) -> GeminiStore:
        """Reuse the store with this display name, or create it on the first run."""
        for store in client.file_search_stores.list():
            if store.display_name == display_name:
                log.info("Using File Search store %s (%s)", store.name, display_name)
                return cls(client, store.name)
        store = client.file_search_stores.create(config={"display_name": display_name})
        log.info("Created File Search store %s (%s)", store.name, display_name)
        return cls(client, store.name)

    def list_documents(self) -> list[RemoteDocument]:
        pager = self._client.file_search_stores.documents.list(
            parent=self.name, config={"page_size": LIST_PAGE_SIZE}
        )
        return [RemoteDocument(name=doc.name, metadata=metadata_to_dict(doc.custom_metadata)) for doc in pager]

    def upload(
        self, path: Path, display_name: str, metadata: dict[str, str], chunking: ChunkingSettings
    ) -> str:
        operation = self._client.file_search_stores.upload_to_file_search_store(
            file_search_store_name=self.name,
            file=str(path),
            config=types.UploadToFileSearchStoreConfig(
                display_name=display_name[:MAX_DISPLAY_NAME],
                mime_type=MARKDOWN_MIME_TYPE,
                custom_metadata=[types.CustomMetadata(key=k, string_value=v) for k, v in metadata.items()],
                chunking_config=types.ChunkingConfig(
                    white_space_config=types.WhiteSpaceConfig(
                        max_tokens_per_chunk=chunking.max_tokens_per_chunk,
                        max_overlap_tokens=chunking.max_overlap_tokens,
                    )
                ),
            ),
        )
        operation = self._wait(operation, path.name)
        response = getattr(operation, "response", None)
        return getattr(response, "document_name", None) or ""

    def delete(self, name: str) -> None:
        self._client.file_search_stores.documents.delete(name=name, config={"force": True})

    def stats(self) -> types.FileSearchStore:
        return self._client.file_search_stores.get(name=self.name)

    def _wait(self, operation: Any, label: str) -> Any:
        deadline = time.monotonic() + OPERATION_TIMEOUT_SECONDS
        while not operation.done:
            if time.monotonic() > deadline:
                raise GeminiStoreError(f"Indexing {label} did not finish in {OPERATION_TIMEOUT_SECONDS}s")
            time.sleep(POLL_INTERVAL_SECONDS)
            operation = self._client.operations.get(operation)
        if operation.error:
            raise GeminiStoreError(f"Indexing {label} failed: {operation.error}")
        return operation


def metadata_to_dict(entries: list[Any] | None) -> dict[str, str]:
    """Flatten SDK CustomMetadata entries; this job only writes string values."""
    return {
        entry.key: entry.string_value
        for entry in entries or []
        if entry.key and entry.string_value is not None
    }
