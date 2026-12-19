import json

from kbsync.scrape import write_articles
from kbsync.zendesk import Article


def article(article_id: int, body: str = "<p>Hi</p>") -> Article:
    return Article(
        id=article_id,
        title=f"Title {article_id}",
        html_url=f"https://support.optisigns.com/hc/en-us/articles/{article_id}-Title-{article_id}",
        body=body,
        updated_at="2026-01-01T00:00:00Z",
    )


def test_writes_one_markdown_file_per_article_named_by_slug(tmp_path):
    results = write_articles([article(1), article(2)], tmp_path)
    assert sorted(p.name for p in tmp_path.glob("*.md")) == ["1-title-1.md", "2-title-2.md"]
    assert (tmp_path / "1-title-1.md").read_text(encoding="utf-8").startswith("# Title 1\n")
    assert [r.slug for r in results] == ["1-title-1", "2-title-2"]


def test_writes_index_with_hash_per_article(tmp_path):
    write_articles([article(1)], tmp_path)
    index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    entry = index["1"]
    assert entry["slug"] == "1-title-1"
    assert entry["updated_at"] == "2026-01-01T00:00:00Z"
    assert len(entry["sha256"]) == 64


def test_hash_changes_only_when_content_changes(tmp_path):
    first = write_articles([article(1)], tmp_path)[0]
    same = write_articles([article(1)], tmp_path)[0]
    changed = write_articles([article(1, body="<p>New</p>")], tmp_path)[0]
    assert first.sha256 == same.sha256
    assert first.sha256 != changed.sha256


def test_removes_markdown_files_for_articles_no_longer_present(tmp_path):
    write_articles([article(1), article(2)], tmp_path)
    write_articles([article(1)], tmp_path)
    assert [p.name for p in tmp_path.glob("*.md")] == ["1-title-1.md"]
