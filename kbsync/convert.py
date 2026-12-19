"""Turn Zendesk article HTML into clean, deterministic Markdown."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from markdownify import ATX, BACKSLASH, MarkdownConverter

from kbsync.zendesk import Article

# Tags that carry no article content.
NOISE_TAGS = ("script", "style", "noscript", "nav", "header", "footer", "form", "button", "svg")
# Presentational wrappers: keep their text, drop the tag.
UNWRAP_TAGS = ("span", "font", "u")
EMPHASIS_TAGS = ("strong", "b", "em", "i")
# Tags that render with the same Markdown marker.
EMPHASIS_GROUP = {"strong": "bold", "b": "bold", "em": "italic", "i": "italic"}
# Zendesk's editor marks "no language" in several ways.
NO_LANGUAGE = {"", "auto", "plaintext", "plain", "text", "none"}

_converter = MarkdownConverter(
    heading_style=ATX,
    bullets="-",
    newline_style=BACKSLASH,  # survives trailing-whitespace stripping
    escape_underscores=False,  # keeps names like file_name readable
    table_infer_header=True,
    code_language_callback=lambda pre: _code_language(pre),
)


def render_document(article: Article) -> str:
    """The full .md file: title, the citation line the assistant quotes, then the body."""
    body = html_to_markdown(article.body)
    return f"# {article.title}\n\nArticle URL: {article.html_url}\n\n{body}\n"


def html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    _clean(soup)
    return _normalize(_converter.convert_soup(soup))


def _clean(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()
    for tag in soup.find_all(UNWRAP_TAGS):
        tag.unwrap()
    _drop_empty_anchors(soup)
    _drop_empty_emphasis(soup)
    _merge_adjacent_emphasis(soup)
    _media_to_links(soup)
    _callout_tables_to_blockquotes(soup)


def _drop_empty_anchors(soup: BeautifulSoup) -> None:
    """`<a name="...">` jump targets have no text and no href."""
    for anchor in soup.find_all("a"):
        if not anchor.get("href") and not anchor.get_text(strip=True) and not anchor.find("img"):
            anchor.decompose()


def _drop_empty_emphasis(soup: BeautifulSoup) -> None:
    """`<strong> </strong>` would otherwise render as stray `** **`."""
    for tag in soup.find_all(EMPHASIS_TAGS):
        if not tag.get_text(strip=True) and not tag.find("img"):
            tag.replace_with(" " if tag.get_text() else "")


def _merge_adjacent_emphasis(soup: BeautifulSoup) -> None:
    """The editor splits bold text into runs: `<b>P</b><b>review</b>` would become `**P****review**`."""
    # Bold inside bold would render as `****text****`.
    for tag in soup.find_all(EMPHASIS_TAGS):
        group = EMPHASIS_GROUP[tag.name]
        if any(EMPHASIS_GROUP.get(parent.name) == group for parent in tag.parents):
            tag.unwrap()
    for tag in soup.find_all(EMPHASIS_TAGS):
        if tag.decomposed:
            continue
        while (follower := _next_same_emphasis(tag)) is not None:
            gap, other = follower
            if gap is not None:
                tag.append(gap.extract())  # keep the space, now inside the run
            for child in list(other.contents):
                tag.append(child)
            other.decompose()


def _next_same_emphasis(tag: Tag) -> tuple[NavigableString | None, Tag] | None:
    """The next sibling with the same marker, allowing only whitespace in between."""
    gap = None
    candidate = tag.next_sibling
    if isinstance(candidate, NavigableString) and not isinstance(candidate, Comment):
        if candidate.strip():
            return None
        gap, candidate = candidate, candidate.next_sibling
    if isinstance(candidate, Tag) and EMPHASIS_GROUP.get(candidate.name) == EMPHASIS_GROUP[tag.name]:
        return gap, candidate
    return None


def _media_to_links(soup: BeautifulSoup) -> None:
    """Embedded players have no Markdown form; keep them as plain links."""
    for media in soup.find_all(["iframe", "video"]):
        source = media.find("source")
        src = media.get("src") or (source.get("src") if source else None)
        if not src:
            media.decompose()
            continue
        link = soup.new_tag("a", href=_absolute_url(src))
        title = (media.get("title") or "").strip()
        if media.name == "iframe":
            link.string = "Embedded video"
        else:
            link.string = f"Video: {title}" if title else "Video"
        media.replace_with(link)


def _callout_tables_to_blockquotes(soup: BeautifulSoup) -> None:
    """The editor builds NOTE/TIP boxes as one-column tables; those read better as quotes."""
    # Reverse order handles nested tables innermost-first.
    for table in reversed(soup.find_all("table")):
        rows = table.find_all("tr")
        cells_per_row = [row.find_all(["td", "th"], recursive=False) for row in rows]
        if not rows or any(len(cells) > 1 for cells in cells_per_row):
            continue
        quote = soup.new_tag("blockquote")
        for cells in cells_per_row:
            for cell in cells:
                block = soup.new_tag("div")
                for child in list(cell.contents):
                    block.append(child)
                quote.append(block)
        table.replace_with(quote)


def _code_language(pre: Tag) -> str | None:
    code = pre.find("code")
    classes = list(pre.get("class") or []) + list((code.get("class") if code else None) or [])
    for css_class in classes:
        if css_class.startswith("language-"):
            language = css_class.removeprefix("language-").lower()
            return None if language in NO_LANGUAGE else language
    return None


def _absolute_url(src: str) -> str:
    return f"https:{src}" if src.startswith("//") else src


def _normalize(markdown: str) -> str:
    text = markdown.replace("\u00a0", " ")
    text = "\n".join(line.rstrip() for line in text.splitlines())
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
