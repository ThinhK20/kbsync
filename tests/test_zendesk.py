import pytest

from kbsync.zendesk import ZendeskError, iter_articles

BASE = "https://help.example.test"


def raw_article(article_id: int, *, draft: bool = False, body: str | None = "<p>x</p>") -> dict:
    return {
        "id": article_id,
        "title": f"Article {article_id}",
        "html_url": f"{BASE}/hc/en-us/articles/{article_id}-Article-{article_id}",
        "body": body,
        "updated_at": "2026-01-01T00:00:00Z",
        "draft": draft,
    }


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict:
        return self._payload


class FakeSession:
    def __init__(self, pages: dict[str, FakeResponse]):
        self.pages = pages
        self.requested: list[str] = []

    def get(self, url: str, params=None, timeout=None) -> FakeResponse:
        self.requested.append(url)
        return self.pages[url]


FIRST_URL = f"{BASE}/api/v2/help_center/en-us/articles.json"
SECOND_URL = f"{FIRST_URL}?page=2"


def two_page_session() -> FakeSession:
    return FakeSession(
        {
            FIRST_URL: FakeResponse(
                200, {"articles": [raw_article(1), raw_article(2, draft=True)], "next_page": SECOND_URL}
            ),
            SECOND_URL: FakeResponse(
                200, {"articles": [raw_article(3), raw_article(4, body=None)], "next_page": None}
            ),
        }
    )


def test_follows_pagination_and_skips_drafts_and_empty_bodies():
    articles = list(iter_articles(two_page_session(), BASE))
    assert [a.id for a in articles] == [1, 3]
    assert articles[0].title == "Article 1"


def test_limit_stops_early_without_fetching_more_pages():
    session = two_page_session()
    articles = list(iter_articles(session, BASE, limit=1))
    assert [a.id for a in articles] == [1]
    assert session.requested == [FIRST_URL]


def test_http_error_raises_zendesk_error():
    session = FakeSession({FIRST_URL: FakeResponse(503)})
    with pytest.raises(ZendeskError, match="503"):
        list(iter_articles(session, BASE))


def test_slug_comes_from_html_url_and_is_lowercase():
    article = next(iter(iter_articles(two_page_session(), BASE)))
    assert article.slug == "1-article-1"
