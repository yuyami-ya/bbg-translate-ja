"""markdown_bridge のラウンドトリップテスト

Markdown → HTML → Markdown を往復した結果が翻訳パイプラインで使うのに
耐える形で保持されていることを検証する。厳密な文字列一致を求めず、
以下の 3 点を確認する:

1. 元のテキスト (コードブロック内含む) が失われないこと
2. 構造要素 (見出し/リスト/コードブロック/引用) が対応する記法で復元されること
3. ``<pre>``/``<code>`` で翻訳対象外になるべきコード本文が、HTML 段階で
   確実に ``<pre><code>`` にラップされていること
"""
from __future__ import annotations

from bbtg_digest.translator.markdown_bridge import (
    html_to_markdown,
    markdown_to_html,
)


def test_empty_string():
    assert markdown_to_html("") == ""
    assert html_to_markdown("") == ""


def test_plain_paragraph_roundtrip():
    md = "Hello world."
    html = markdown_to_html(md)
    assert "<p>Hello world.</p>" in html
    assert html_to_markdown(html) == "Hello world."


def test_heading_roundtrip():
    md = "# Title\n\n## Subtitle"
    html = markdown_to_html(md)
    assert "<h1>Title</h1>" in html
    assert "<h2>Subtitle</h2>" in html
    assert html_to_markdown(html) == "# Title\n\n## Subtitle"


def test_fenced_code_block_wraps_in_pre_code():
    """GCT の format=html でコードブロックが翻訳対象外になるには
    <pre><code> のラップが必須である。この保護が掛かっていることを検証する。
    """
    md = (
        "Here is code:\n\n"
        "```python\n"
        "def greet():\n"
        "    print('hello')\n"
        "```\n"
    )
    html = markdown_to_html(md)
    assert "<pre>" in html
    assert "<code" in html
    assert "def greet():" in html
    assert "print('hello')" in html


def test_fenced_code_block_roundtrip_preserves_body():
    """言語ヒント (```python) は往復で失われるが、コード本文は保持される"""
    md = (
        "```python\n"
        "def greet():\n"
        "    print('hello')\n"
        "```"
    )
    restored = html_to_markdown(markdown_to_html(md))
    assert "def greet():" in restored
    assert "print('hello')" in restored
    # コードブロックのフェンスは残る
    assert "```" in restored


def test_inline_code_roundtrip():
    md = "Use `grep` to search."
    html = markdown_to_html(md)
    assert "<code>grep</code>" in html
    assert html_to_markdown(html) == "Use `grep` to search."


def test_unordered_list_roundtrip():
    md = "- apple\n- banana\n- cherry"
    html = markdown_to_html(md)
    assert "<ul>" in html
    assert "<li>apple</li>" in html
    assert html_to_markdown(html) == "- apple\n- banana\n- cherry"


def test_ordered_list_roundtrip():
    md = "1. first\n2. second\n3. third"
    html = markdown_to_html(md)
    assert "<ol>" in html
    assert html_to_markdown(html) == "1. first\n2. second\n3. third"


def test_nested_list_roundtrip():
    md = "- item1\n    - nested1\n    - nested2\n- item2"
    html = markdown_to_html(md)
    # ネストされた <ul> が 2 つ
    assert html.count("<ul>") == 2
    restored = html_to_markdown(html)
    # インデントが 4 → 2 に変わるが構造は維持される
    assert "- item1" in restored
    assert "  - nested1" in restored
    assert "  - nested2" in restored
    assert "- item2" in restored


def test_bold_italic_roundtrip():
    md = "This is **bold** and *italic*."
    html = markdown_to_html(md)
    assert "<strong>bold</strong>" in html
    assert "<em>italic</em>" in html
    assert html_to_markdown(html) == "This is **bold** and *italic*."


def test_link_roundtrip():
    md = "Visit [ByteByteGo](https://blog.bytebytego.com/) for details."
    html = markdown_to_html(md)
    assert '<a href="https://blog.bytebytego.com/">ByteByteGo</a>' in html
    assert (
        html_to_markdown(html)
        == "Visit [ByteByteGo](https://blog.bytebytego.com/) for details."
    )


def test_blockquote_roundtrip():
    md = "> This is a quote.\n> With two lines."
    html = markdown_to_html(md)
    assert "<blockquote>" in html
    restored = html_to_markdown(html)
    assert "> This is a quote." in restored
    assert "> With two lines." in restored


def test_mixed_content_preserves_everything():
    """見出し・段落・コードブロック・リストが混在したケースで
    テキストが失われないことと、構造が復元されることを検証する
    """
    md = (
        "# Architecture\n\n"
        "This is an intro paragraph.\n\n"
        "## Code example\n\n"
        "```go\n"
        "func Add(a, b int) int {\n"
        "    return a + b\n"
        "}\n"
        "```\n\n"
        "Key points:\n\n"
        "- First point\n"
        "- Second point"
    )
    html = markdown_to_html(md)
    restored = html_to_markdown(html)

    # 見出し
    assert "# Architecture" in restored
    assert "## Code example" in restored
    # 段落
    assert "This is an intro paragraph." in restored
    assert "Key points:" in restored
    # コードブロック本文
    assert "func Add(a, b int) int" in restored
    assert "return a + b" in restored
    # リスト
    assert "- First point" in restored
    assert "- Second point" in restored


def test_code_block_content_not_wrapped_in_p():
    """コードブロック内のテキストが <p> でラップされていないこと。
    <p> でラップされてしまうと GCT が翻訳してしまう。
    """
    md = "```\nSELECT * FROM users WHERE id = 1;\n```"
    html = markdown_to_html(md)
    # <pre> の外側には <p> が無い
    assert "<p>SELECT" not in html
    assert "<pre>" in html
    assert "SELECT * FROM users WHERE id = 1;" in html
