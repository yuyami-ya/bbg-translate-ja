"""Markdown と HTML の相互変換

Google Cloud Translate v2 の ``format=html`` は ``<pre>`` / ``<code>`` 内の
テキストを翻訳対象から外す仕様のため、Markdown 本文は一度 HTML に変換して
から GCT に渡すのが安全である。本モジュールはその往復変換を担う。

典型的な使い方::

    html = markdown_to_html(section.content)
    translated_html = gct.translate_text(html, format="html")
    translated_md = html_to_markdown(translated_html)
"""
from __future__ import annotations

import markdown as _md
from markdownify import markdownify as _html_to_md

# python-markdown の拡張。Substack 記事で頻出するコードブロック/テーブル/リストに対応する。
_MD_EXTENSIONS = [
    "fenced_code",
    "tables",
    "sane_lists",
]


def markdown_to_html(md: str) -> str:
    """Markdown を HTML に変換する

    fenced code block (``` で囲む) を ``<pre><code>`` に展開するため、
    ``fenced_code`` 拡張を必須とする。この保護が GCT 翻訳時に
    コード内テキストが誤訳されるのを防ぐ鍵である。
    """
    if not md:
        return ""
    return _md.markdown(md, extensions=_MD_EXTENSIONS)


def html_to_markdown(html: str) -> str:
    """HTML を Markdown に変換する

    見出しは ATX 形式 (``# heading``)、箇条書きマーカーは ``-`` に統一する。
    """
    if not html:
        return ""
    return _html_to_md(
        html,
        heading_style="ATX",
        bullets="-",
    )
