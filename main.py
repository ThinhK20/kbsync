"""Daily job: scrape the Help Center to Markdown, then sync the delta to Gemini File Search.

    python main.py                 # scrape + upload changes
    python main.py --scrape-only   # just refresh data/articles
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from kbsync.config import Settings, load_gemini_settings, load_settings
from kbsync.scrape import ScrapedArticle, scrape
from kbsync.sync import SyncReport, sync_store
from kbsync.zendesk import ZendeskError

log = logging.getLogger("kbsync")

LAST_RUN_FILENAME = "last_run.json"
EXIT_OK, EXIT_FAILED, EXIT_CONFIG = 0, 1, 2


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    load_dotenv()  # local convenience; real env vars win, containers pass -e
    try:
        settings = load_settings()
    except ValueError as exc:
        logging.basicConfig(level=logging.INFO)
        log.error("Invalid configuration: %s", exc)
        return EXIT_CONFIG

    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # The SDK's HTTP client logs every request at INFO; keep the job log readable.
    for noisy in ("httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    try:
        articles = scrape(settings.output_dir, settings.base_url, locale=settings.locale, limit=settings.limit)
    except ZendeskError:
        log.exception("Scrape failed")
        return EXIT_FAILED
    if args.scrape_only:
        return EXIT_OK
    return _upload(settings, articles)


def _upload(settings: Settings, articles: list[ScrapedArticle]) -> int:
    try:
        gemini = load_gemini_settings()
    except ValueError as exc:
        log.error("Invalid configuration: %s", exc)
        return EXIT_CONFIG

    # Imported here so --scrape-only works without the Gemini SDK configured.
    from kbsync.gemini import GeminiStore, make_client

    client = make_client(gemini.api_key)
    try:
        store = GeminiStore.open(client, gemini.store_display_name)
        report = sync_store(
            store,
            articles,
            settings.output_dir,
            gemini.chunking,
            prune=settings.limit is None,  # only a full scrape may delete
            max_workers=gemini.upload_workers,
        )
        stats = store.stats()
    except Exception:
        log.exception("Sync with Gemini failed")
        return EXIT_FAILED

    _log_report(report, gemini.chunking.label, stats.active_documents_count)
    _write_last_run(settings.output_dir.parent, store.name, report)
    return EXIT_FAILED if report.failed else EXIT_OK


def _log_report(report: SyncReport, chunking: str, active_documents: int | None) -> None:
    log.info(
        "Sync complete: added=%d updated=%d skipped=%d deleted=%d failed=%d",
        report.added, report.updated, report.skipped, report.deleted, report.failed,
    )
    log.info(
        "Embedded this run: %d files, ~%d chunks (chunking %s tokens, estimated)",
        report.files_uploaded, report.chunks_uploaded, chunking,
    )
    log.info(
        "Store now: %d articles, ~%d chunks; Gemini reports %s active documents",
        report.total_files, report.total_chunks, active_documents,
    )


def _write_last_run(data_dir: Path, store_name: str, report: SyncReport) -> None:
    artefact = {
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "store": store_name,
        **asdict(report),
    }
    path = data_dir / LAST_RUN_FILENAME
    path.write_text(json.dumps(artefact, indent=2) + "\n", encoding="utf-8")
    log.info("Wrote %s", path)


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scrape-only", action="store_true", help="skip the Gemini upload")
    return parser.parse_args(argv)


if __name__ == "__main__":
    sys.exit(main())
