from kbsync.convert import html_to_markdown, render_document
from kbsync.zendesk import Article


def make_article(**overrides) -> Article:
    fields = {
        "id": 123,
        "title": "How to Add a YouTube Video",
        "html_url": "https://support.optisigns.com/hc/en-us/articles/123-How-to-Add-a-YouTube-Video",
        "body": "<p>Hello</p>",
        "updated_at": "2026-12-11T18:06:45Z",
    }
    return Article(**{**fields, **overrides})


def test_headings_become_atx():
    md = html_to_markdown("<h2>Setup</h2><p>Text</p><h3>Step</h3>")
    assert "## Setup" in md
    assert "### Step" in md


def test_relative_and_anchor_links_are_preserved_verbatim():
    md = html_to_markdown(
        '<p><a href="#Needed">Jump</a> and <a href="/hc/en-us/articles/9-Foo">Foo</a></p>'
    )
    assert "[Jump](#Needed)" in md
    assert "[Foo](/hc/en-us/articles/9-Foo)" in md


def test_empty_named_anchors_are_dropped():
    md = html_to_markdown('<p><a name="WhatYoullNeed"></a></p><h2>What You Need</h2>')
    assert md == "## What You Need"


def test_code_block_is_fenced_with_language():
    md = html_to_markdown(
        '<pre class="wysiwyg-code-block"><code class="language-bash">npm i\nnpm start\n</code></pre>'
    )
    assert "```bash\nnpm i\nnpm start\n```" in md


def test_auto_language_code_block_has_no_language_tag():
    md = html_to_markdown('<pre><code class="language-auto">/plugin install x</code></pre>')
    assert "```\n/plugin install x\n```" in md


def test_single_column_callout_table_becomes_blockquote():
    md = html_to_markdown(
        "<table><tbody><tr><td><p><strong>NOTE</strong></p></td></tr>"
        "<tr><td>Files in Trash still count toward storage.</td></tr></tbody></table>"
    )
    assert "|" not in md
    assert "> **NOTE**" in md
    assert "> Files in Trash still count toward storage." in md


def test_multi_column_table_stays_a_table():
    md = html_to_markdown(
        "<table><tbody><tr><td>Plan</td><td>Limit</td></tr>"
        "<tr><td>Free</td><td>3 screens</td></tr></tbody></table>"
    )
    assert "| Plan | Limit |" in md
    assert "| Free | 3 screens |" in md


def test_iframe_embed_becomes_link_with_https():
    md = html_to_markdown('<p><iframe src="//www.youtube-nocookie.com/embed/abc"></iframe></p>')
    assert "[Embedded video](https://www.youtube-nocookie.com/embed/abc)" in md


def test_video_tag_becomes_link_using_title():
    md = html_to_markdown('<video title="Turn Off AI" src="https://x.test/v.mp4"></video>')
    assert "[Video: Turn Off AI](https://x.test/v.mp4)" in md


def test_noise_tags_are_removed_but_text_kept():
    md = html_to_markdown(
        '<script>track()</script><style>p{}</style>'
        '<p><span style="color:red">Red</span> <font>text</font> <u>here</u></p>'
    )
    assert md == "Red text here"


def test_adjacent_bold_runs_are_merged():
    md = html_to_markdown(
        "<p><strong>P</strong><strong>review</strong> and "
        "<strong>Add</strong> <b>screen</b> and <em>a</em><i>b</i></p>"
    )
    assert md == "**Preview** and **Add screen** and *ab*"


def test_nested_bold_is_flattened():
    md = html_to_markdown("<p><strong><b>Thank You</b></strong> - text</p>")
    assert md == "**Thank You** - text"


def test_separate_bold_words_with_text_between_stay_separate():
    md = html_to_markdown("<p><strong>Save</strong> then <strong>Publish</strong></p>")
    assert md == "**Save** then **Publish**"


def test_nbsp_and_excess_blank_lines_are_normalized():
    md = html_to_markdown("<p>a\u00a0b</p><p>&nbsp;</p><p></p><p>c</p>")
    assert md == "a b\n\nc"


def test_images_keep_alt_text_and_src():
    md = html_to_markdown('<p><img src="https://support.optisigns.com/a.png" alt="Add screen"></p>')
    assert "![Add screen](https://support.optisigns.com/a.png)" in md


def test_render_document_has_title_and_article_url_line():
    doc = render_document(make_article(body="<p>Body text</p>"))
    lines = doc.splitlines()
    assert lines[0] == "# How to Add a YouTube Video"
    assert "Article URL: https://support.optisigns.com/hc/en-us/articles/123-How-to-Add-a-YouTube-Video" in lines
    assert doc.endswith("Body text\n")


def test_render_document_is_deterministic():
    article = make_article()
    assert render_document(article) == render_document(article)
