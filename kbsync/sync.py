"""Bring a document store in line with the scraped articles, uploading only the delta.

The store itself is the state: every document carries the article id, the SHA-256
of its Markdown and the chunking settings in its custom metadata. Nothing has to be
persisted between runs, which suits a stateless container on a cron schedule.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from kbsync.scrape import ScrapedArticle

log = logging.getLogger(__name__)

# Rough English average; the service does not report its real chunk count.
CHARS_PER_TOKEN = 4


@dataclass(frozen=True)
class ChunkingSettings:
    max_tokens_per_chunk: int
    max_overlap_tokens: int

    def __post_init__(self) -> None:
        if self.max_tokens_per_chunk <= 0 or self.max_overlap_tokens < 0:
            raise ValueError("Chunk sizes must be positive")
        if self.max_overlap_tokens >= self.max_tokens_per_chunk:
            raise ValueError("Chunk overlap must be smaller than the chunk size")

    @property
    def label(self) -> str:
        return f"{self.max_tokens_per_chunk}/{self.max_overlap_tokens}"


@dataclass(frozen=True)
class RemoteDocument:
    name: str
    metadata: Mapping[str, str] = field(default_factory=dict)

    @property
    def article_id(self) -> str | None:
        return self.metadata.get("article_id")


class DocumentStore(Protocol):
    def list_documents(self) -> list[RemoteDocument]: ...

    def upload(
        self, path: Path, display_name: str, metadata: dict[str, str], chunking: ChunkingSettings
    ) -> str: ...

    def delete(self, name: str) -> None: ...


@dataclass(frozen=True)
class SyncReport:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    deleted: int = 0
    failed: int = 0
    files_uploaded: int = 0
    chunks_uploaded: int = 0  # estimated
    total_files: int = 0
    total_chunks: int = 0  # estimated


@dataclass(frozen=True)
class _Plan:
    article: ScrapedArticle
    action: str  # "add" | "update" | "skip"
    stale: tuple[RemoteDocument, ...]  # to delete once the plan has succeeded


def estimate_chunks(text: str, chunking: ChunkingSettings) -> int:
    tokens = math.ceil(len(text) / CHARS_PER_TOKEN)
    if tokens == 0:
        return 0
    if tokens <= chunking.max_tokens_per_chunk:
        return 1
    stride = chunking.max_tokens_per_chunk - chunking.max_overlap_tokens
    return 1 + math.ceil((tokens - chunking.max_tokens_per_chunk) / stride)


def sync_store(
    store: DocumentStore,
    articles: Iterable[ScrapedArticle],
    articles_dir: Path,
    chunking: ChunkingSettings,
    *,
    prune: bool = False,
    max_workers: int = 1,
) -> SyncReport:
    """Upload new and changed articles, skip unchanged ones, and optionally delete vanished ones.

    `prune` must only be set when `articles` is the complete Help Center, or a
    partial scrape would delete everything it did not see.
    """
    articles = list(articles)
    remote = _group_by_article(store.list_documents())
    plans = [_plan(article, remote.get(str(article.id), []), chunking) for article in articles]

    to_upload = [p for p in plans if p.action != "skip"]
    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        succeeded = list(pool.map(lambda p: _upload(store, p, articles_dir, chunking), to_upload))

    uploaded = [p for p, ok in zip(to_upload, succeeded) if ok]
    failed = len(to_upload) - len(uploaded)

    # Old versions go only after their replacement is in, so a failure never leaves a gap.
    stale = [doc for p in plans if p.action == "skip" or p in uploaded for doc in p.stale]
    gone: list[RemoteDocument] = []
    if prune:
        live_ids = {str(a.id) for a in articles}
        gone = [doc for article_id, docs in remote.items() if article_id not in live_ids for doc in docs]
    delete_failures = _delete_all(store, stale + gone)

    chunks = {a.id: estimate_chunks(_read(articles_dir, a), chunking) for a in articles}
    return SyncReport(
        added=sum(p.action == "add" for p in uploaded),
        updated=sum(p.action == "update" for p in uploaded),
        skipped=sum(p.action == "skip" for p in plans),
        deleted=len(_ids_of(gone)),
        failed=failed + delete_failures,
        files_uploaded=len(uploaded),
        chunks_uploaded=sum(chunks[p.article.id] for p in uploaded),
        total_files=len(articles),
        total_chunks=sum(chunks.values()),
    )


def _group_by_article(documents: list[RemoteDocument]) -> dict[str, list[RemoteDocument]]:
    grouped: dict[str, list[RemoteDocument]] = defaultdict(list)
    for doc in documents:
        if doc.article_id is None:
            log.warning("Leaving %s alone: it has no article_id metadata", doc.name)
            continue
        grouped[doc.article_id].append(doc)
    return grouped


def _plan(article: ScrapedArticle, existing: list[RemoteDocument], chunking: ChunkingSettings) -> _Plan:
    current = [doc for doc in existing if _is_current(doc, article, chunking)]
    if current:
        keep = current[0]
        return _Plan(article, "skip", tuple(doc for doc in existing if doc is not keep))
    action = "update" if existing else "add"
    return _Plan(article, action, tuple(existing))


def _is_current(doc: RemoteDocument, article: ScrapedArticle, chunking: ChunkingSettings) -> bool:
    return doc.metadata.get("sha256") == article.sha256 and doc.metadata.get("chunking") == chunking.label


def _upload(store: DocumentStore, plan: _Plan, articles_dir: Path, chunking: ChunkingSettings) -> bool:
    article = plan.article
    try:
        store.upload(_path(articles_dir, article), article.title, _metadata(article, chunking), chunking)
    except Exception:  # one bad article must not stop the run; it is retried tomorrow
        log.exception("Upload failed for %s", article.slug)
        return False
    log.info("%s %s", "Added" if plan.action == "add" else "Updated", article.slug)
    return True


def _delete_all(store: DocumentStore, documents: list[RemoteDocument]) -> int:
    failures = 0
    for doc in documents:
        try:
            store.delete(doc.name)
            log.info("Deleted %s (article %s)", doc.name, doc.article_id)
        except Exception:
            log.exception("Delete failed for %s", doc.name)
            failures += 1
    return failures


def _metadata(article: ScrapedArticle, chunking: ChunkingSettings) -> dict[str, str]:
    return {
        "article_id": str(article.id),
        "sha256": article.sha256,
        "url": article.url,
        "slug": article.slug,
        "updated_at": article.updated_at,
        "chunking": chunking.label,
    }


def _ids_of(documents: list[RemoteDocument]) -> set[str]:
    return {doc.article_id for doc in documents if doc.article_id is not None}


def _path(articles_dir: Path, article: ScrapedArticle) -> Path:
    return articles_dir / f"{article.slug}.md"


def _read(articles_dir: Path, article: ScrapedArticle) -> str:
    return _path(articles_dir, article).read_text(encoding="utf-8")
