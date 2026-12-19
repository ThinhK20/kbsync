from pathlib import Path

import pytest

from kbsync.scrape import ScrapedArticle
from kbsync.sync import ChunkingSettings, RemoteDocument, estimate_chunks, sync_store

CHUNKING = ChunkingSettings(max_tokens_per_chunk=400, max_overlap_tokens=60)


class FakeStore:
    """In-memory stand-in for the Gemini File Search store."""

    def __init__(self, documents: list[RemoteDocument] | None = None, fail_slugs: set[str] = frozenset()):
        self.documents = {d.name: d for d in documents or []}
        self.fail_slugs = fail_slugs
        self.uploads: list[str] = []
        self.deletes: list[str] = []
        self._counter = 0

    def list_documents(self) -> list[RemoteDocument]:
        return list(self.documents.values())

    def upload(self, path: Path, display_name: str, metadata: dict[str, str], chunking: ChunkingSettings) -> str:
        if path.stem in self.fail_slugs:
            raise RuntimeError("boom")
        assert path.exists()
        self._counter += 1
        name = f"fileSearchStores/s/documents/doc-{self._counter}"
        self.documents[name] = RemoteDocument(name=name, metadata=dict(metadata))
        self.uploads.append(path.stem)
        return name

    def delete(self, name: str) -> None:
        del self.documents[name]
        self.deletes.append(name)


def scraped(article_id: int, sha: str = "a" * 64) -> ScrapedArticle:
    return ScrapedArticle(
        id=article_id,
        slug=f"{article_id}-title",
        title=f"Title {article_id}",
        url=f"https://support.optisigns.com/hc/en-us/articles/{article_id}-Title",
        updated_at="2026-01-01T00:00:00Z",
        sha256=sha,
    )


@pytest.fixture
def articles_dir(tmp_path: Path) -> Path:
    for article_id in (1, 2, 3):
        (tmp_path / f"{article_id}-title.md").write_text("word " * 500, encoding="utf-8")
    return tmp_path


def test_first_run_uploads_everything_with_metadata(articles_dir):
    store = FakeStore()
    report = sync_store(store, [scraped(1), scraped(2)], articles_dir, CHUNKING)
    assert (report.added, report.updated, report.skipped, report.deleted) == (2, 0, 0, 0)
    metadata = store.list_documents()[0].metadata
    assert metadata["article_id"] == "1"
    assert metadata["sha256"] == "a" * 64
    assert metadata["url"].startswith("https://support.optisigns.com/")
    assert metadata["chunking"] == "400/60"


def test_second_run_with_same_content_uploads_nothing(articles_dir):
    store = FakeStore()
    sync_store(store, [scraped(1), scraped(2)], articles_dir, CHUNKING)
    store.uploads.clear()
    report = sync_store(store, [scraped(1), scraped(2)], articles_dir, CHUNKING)
    assert (report.added, report.updated, report.skipped) == (0, 0, 2)
    assert store.uploads == []


def test_changed_article_is_reuploaded_and_old_version_deleted(articles_dir):
    store = FakeStore()
    sync_store(store, [scraped(1)], articles_dir, CHUNKING)
    old_name = store.list_documents()[0].name
    report = sync_store(store, [scraped(1, sha="b" * 64)], articles_dir, CHUNKING)
    assert report.updated == 1
    assert store.deletes == [old_name]
    [doc] = store.list_documents()
    assert doc.metadata["sha256"] == "b" * 64


def test_changed_chunking_settings_trigger_reupload(articles_dir):
    store = FakeStore()
    sync_store(store, [scraped(1)], articles_dir, CHUNKING)
    report = sync_store(store, [scraped(1)], articles_dir, ChunkingSettings(800, 100))
    assert report.updated == 1


def test_articles_gone_from_help_center_are_deleted_when_pruning(articles_dir):
    store = FakeStore()
    sync_store(store, [scraped(1), scraped(2)], articles_dir, CHUNKING)
    report = sync_store(store, [scraped(1)], articles_dir, CHUNKING, prune=True)
    assert report.deleted == 1
    assert [d.metadata["article_id"] for d in store.list_documents()] == ["1"]


def test_without_pruning_unlisted_articles_are_kept(articles_dir):
    store = FakeStore()
    sync_store(store, [scraped(1), scraped(2)], articles_dir, CHUNKING)
    report = sync_store(store, [scraped(1)], articles_dir, CHUNKING, prune=False)
    assert report.deleted == 0
    assert len(store.list_documents()) == 2


def test_documents_without_our_metadata_are_never_touched(articles_dir):
    foreign = RemoteDocument(name="fileSearchStores/s/documents/manual", metadata={})
    store = FakeStore([foreign])
    sync_store(store, [scraped(1)], articles_dir, CHUNKING, prune=True)
    assert foreign.name in store.documents
    assert store.deletes == []


def test_duplicate_copies_of_an_unchanged_article_are_cleaned_up(articles_dir):
    meta = {"article_id": "1", "sha256": "a" * 64, "chunking": "400/60"}
    store = FakeStore(
        [
            RemoteDocument(name="fileSearchStores/s/documents/x", metadata=meta),
            RemoteDocument(name="fileSearchStores/s/documents/y", metadata=meta),
        ]
    )
    report = sync_store(store, [scraped(1)], articles_dir, CHUNKING)
    assert report.skipped == 1
    assert store.uploads == []
    assert len(store.list_documents()) == 1


def test_failed_upload_is_counted_and_keeps_the_old_version(articles_dir):
    store = FakeStore()
    sync_store(store, [scraped(1), scraped(2)], articles_dir, CHUNKING)
    store.fail_slugs = {"1-title"}
    report = sync_store(store, [scraped(1, sha="b" * 64), scraped(2, sha="c" * 64)], articles_dir, CHUNKING)
    assert report.failed == 1
    assert report.updated == 1
    shas = sorted(d.metadata["sha256"] for d in store.list_documents())
    assert shas == ["a" * 64, "c" * 64]  # article 1 still has its old version


def test_report_counts_uploaded_files_and_estimated_chunks(articles_dir):
    report = sync_store(FakeStore(), [scraped(1), scraped(2)], articles_dir, CHUNKING)
    assert report.files_uploaded == 2
    assert report.chunks_uploaded == 2 * estimate_chunks("word " * 500, CHUNKING)


@pytest.mark.parametrize(
    ("chars", "expected"),
    [
        (0, 0),
        (4 * 400, 1),  # exactly one full chunk
        (4 * 401, 2),  # spills into a second chunk
        (4 * (400 + 340 * 2), 3),  # each extra chunk adds max - overlap tokens
    ],
)
def test_estimate_chunks(chars, expected):
    assert estimate_chunks("x" * chars, CHUNKING) == expected
