"""Scrape the Help Center into a folder of `<slug>.md` files plus an index."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from kbsync.convert import render_document
from kbsync.zendesk import Article, HttpSession, build_session, iter_articles

log = logging.getLogger(__name__)

INDEX_FILENAME = "index.json"


@dataclass(frozen=True)
class ScrapedArticle:
    id: int
    slug: str
    title: str
    url: str
    updated_at: str
    sha256: str  # of the Markdown document; the change-detection key


def scrape(
    output_dir: Path,
    base_url: str,
    locale: str = "en-us",
    limit: int | None = None,
    session: HttpSession | None = None,
) -> list[ScrapedArticle]:
    articles = iter_articles(session or build_session(), base_url, locale=locale, limit=limit)
    results = write_articles(articles, output_dir)
    log.info("Scraped %d articles into %s", len(results), output_dir)
    return results


def write_articles(articles: Iterable[Article], output_dir: Path) -> list[ScrapedArticle]:
    """Write each article as Markdown; the folder ends up mirroring exactly this set."""
    output_dir.mkdir(parents=True, exist_ok=True)
    results = [_write_one(article, output_dir) for article in articles]
    _remove_stale_files(output_dir, keep={f"{r.slug}.md" for r in results})
    _write_index(output_dir, results)
    return results


def _write_one(article: Article, output_dir: Path) -> ScrapedArticle:
    document = render_document(article)
    path = output_dir / f"{article.slug}.md"
    # Leave unchanged files alone so their timestamps stay meaningful.
    if not path.exists() or path.read_text(encoding="utf-8") != document:
        path.write_text(document, encoding="utf-8", newline="\n")
    return ScrapedArticle(
        id=article.id,
        slug=article.slug,
        title=article.title,
        url=article.html_url,
        updated_at=article.updated_at,
        sha256=hashlib.sha256(document.encode("utf-8")).hexdigest(),
    )


def _remove_stale_files(output_dir: Path, keep: set[str]) -> None:
    for path in output_dir.glob("*.md"):
        if path.name not in keep:
            log.info("Removing %s (article gone or renamed)", path.name)
            path.unlink()


def _write_index(output_dir: Path, results: list[ScrapedArticle]) -> None:
    index = {
        str(r.id): {key: value for key, value in asdict(r).items() if key != "id"}
        for r in results
    }
    (output_dir / INDEX_FILENAME).write_text(
        json.dumps(index, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
