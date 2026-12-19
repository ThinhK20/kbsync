"""Read published articles from the public Zendesk Help Center API."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import unquote, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

PAGE_SIZE = 100  # Zendesk's maximum per_page
REQUEST_TIMEOUT_SECONDS = 30
MAX_RETRIES = 5
RETRY_BACKOFF_SECONDS = 1.0
RETRY_STATUSES = (429, 500, 502, 503, 504)
USER_AGENT = "kbsync/1.0"


class ZendeskError(RuntimeError):
    """The Help Center API returned something we cannot use."""


class HttpSession(Protocol):
    def get(self, url: str, params: Any = None, timeout: Any = None) -> Any: ...


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    html_url: str
    body: str
    updated_at: str

    @property
    def slug(self) -> str:
        """`<id>-<title-words>`, taken from the article URL so it is stable and unique."""
        last_segment = unquote(urlparse(self.html_url).path.rstrip("/").rsplit("/", 1)[-1])
        slug = re.sub(r"[^a-z0-9]+", "-", last_segment.lower()).strip("-")
        return slug or str(self.id)


def build_session() -> requests.Session:
    """A session that retries rate limits and transient server errors with backoff."""
    retry = Retry(
        total=MAX_RETRIES,
        backoff_factor=RETRY_BACKOFF_SECONDS,
        status_forcelist=RETRY_STATUSES,
        allowed_methods=("GET",),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def iter_articles(
    session: HttpSession,
    base_url: str,
    locale: str = "en-us",
    limit: int | None = None,
) -> Iterator[Article]:
    """Yield published articles page by page, stopping early once `limit` is reached."""
    url: str | None = f"{base_url.rstrip('/')}/api/v2/help_center/{locale}/articles.json"
    params: dict[str, Any] | None = {"per_page": PAGE_SIZE}
    yielded = 0

    while url:
        payload = _get_json(session, url, params)
        for raw in payload.get("articles", []):
            if raw.get("draft") or not raw.get("body"):
                log.debug("Skipping draft or empty article %s", raw.get("id"))
                continue
            yield _to_article(raw)
            yielded += 1
            if limit is not None and yielded >= limit:
                return
        url = payload.get("next_page")
        params = None  # next_page already carries the query string


def _get_json(session: HttpSession, url: str, params: dict[str, Any] | None) -> dict[str, Any]:
    try:
        response = session.get(url, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        raise ZendeskError(f"Request to {url} failed: {exc}") from exc
    if response.status_code != 200:
        raise ZendeskError(f"GET {url} returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise ZendeskError(f"GET {url} did not return JSON") from exc


def _to_article(raw: dict[str, Any]) -> Article:
    try:
        return Article(
            id=int(raw["id"]),
            title=str(raw["title"]).strip(),
            html_url=str(raw["html_url"]),
            body=str(raw["body"]),
            updated_at=str(raw["updated_at"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ZendeskError(f"Malformed article payload (id={raw.get('id')}): {exc}") from exc
