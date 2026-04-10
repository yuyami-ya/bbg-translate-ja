"""extractor.isolate_article_body と extract_html_metadata のテスト"""
from pathlib import Path

import pytest

from bbtg_digest.content.extractor import (
    BODY_CANDIDATE_SELECTORS,
    extract_article,
    extract_html_metadata,
    isolate_article_body,
)


SPOTIFY_SAMPLE_PATH = Path("tmp/paid-sample-spotify.html")


def _skip_if_no_sample() -> str:
    if not SPOTIFY_SAMPLE_PATH.is_file():
        pytest.skip(f"実サンプル {SPOTIFY_SAMPLE_PATH} が無いためスキップする")
    return SPOTIFY_SAMPLE_PATH.read_text(encoding="utf-8")


class TestIsolateArticleBody:
    def test_prefers_div_body_over_article(self) -> None:
        html = """
        <html><body>
          <article><p>外側の article</p></article>
          <div class="body"><p>中身: div.body の本文</p></div>
        </body></html>
        """
        result = isolate_article_body(html)
        assert "div.body の本文" in result
        # div.body が最優先なので article 側は返らない
        assert "外側の article" not in result

    def test_falls_back_to_article_when_no_body(self) -> None:
        html = """
        <html><body>
          <article><p>article 経由の本文</p></article>
        </body></html>
        """
        result = isolate_article_body(html)
        assert "article 経由の本文" in result

    def test_falls_back_to_available_content(self) -> None:
        html = """
        <html><body>
          <div class="available-content"><p>available-content 経由</p></div>
        </body></html>
        """
        result = isolate_article_body(html)
        assert "available-content 経由" in result

    def test_falls_back_to_post_content(self) -> None:
        html = """
        <html><body>
          <div class="post-content"><p>post-content 経由</p></div>
        </body></html>
        """
        result = isolate_article_body(html)
        assert "post-content 経由" in result

    def test_returns_whole_html_when_no_candidate(self) -> None:
        html = "<html><body><p>どの候補にもヒットしない</p></body></html>"
        result = isolate_article_body(html)
        assert "どの候補にもヒットしない" in result

    def test_removes_script_and_style(self) -> None:
        html = """
        <html><body>
          <div class="body">
            <script>alert('xss')</script>
            <style>body { color: red; }</style>
            <p>本文テキスト</p>
            <iframe src="https://evil.example.com"></iframe>
            <noscript>noscript content</noscript>
            <svg><circle></circle></svg>
          </div>
        </body></html>
        """
        result = isolate_article_body(html)
        assert "本文テキスト" in result
        assert "alert" not in result
        assert "color: red" not in result
        assert "iframe" not in result
        assert "noscript" not in result
        assert "<svg" not in result

    def test_candidate_order_is_documented(self) -> None:
        # 将来の変更者向け: 候補順序は定数で管理されている
        assert BODY_CANDIDATE_SELECTORS[0] == "div.body"
        assert "article" in BODY_CANDIDATE_SELECTORS
        assert "div.available-content" in BODY_CANDIDATE_SELECTORS

    def test_real_substack_sample(self) -> None:
        html = _skip_if_no_sample()
        result = isolate_article_body(html)
        # Spotify 記事のセクション見出しが本文中に残っている
        assert "Two-Week Journey" in result or "Spotify Release" in result
        # script タグは除去されている
        assert "<script" not in result


class TestExtractHtmlMetadata:
    def test_title_from_og_title_preferred(self) -> None:
        html = """
        <html><head>
          <title>(3) Old title in title tag</title>
          <meta property="og:title" content="Clean OG Title">
        </head></html>
        """
        meta = extract_html_metadata(html)
        assert meta["title"] == "Clean OG Title"

    def test_title_from_title_tag_strips_unread_prefix(self) -> None:
        html = """
        <html><head>
          <title>(5) Article Title With Unread Count</title>
        </head></html>
        """
        meta = extract_html_metadata(html)
        assert meta["title"] == "Article Title With Unread Count"

    def test_title_none_when_absent(self) -> None:
        html = "<html><head></head></html>"
        meta = extract_html_metadata(html)
        assert meta["title"] is None

    def test_published_at_from_meta(self) -> None:
        html = """
        <html><head>
          <meta property="article:published_time" content="2026-04-09T00:00:00+00:00">
        </head></html>
        """
        meta = extract_html_metadata(html)
        assert meta["published_at"] == "2026-04-09T00:00:00+00:00"

    def test_published_at_none_when_absent(self) -> None:
        html = "<html><head></head></html>"
        meta = extract_html_metadata(html)
        assert meta["published_at"] is None

    def test_source_url_prefers_canonical(self) -> None:
        html = """
        <html><head>
          <link rel="canonical" href="https://example.com/canonical">
          <meta property="og:url" content="https://example.com/og">
        </head></html>
        """
        meta = extract_html_metadata(html)
        assert meta["source_url"] == "https://example.com/canonical"

    def test_source_url_falls_back_to_og_url(self) -> None:
        html = """
        <html><head>
          <meta property="og:url" content="https://example.com/og">
        </head></html>
        """
        meta = extract_html_metadata(html)
        assert meta["source_url"] == "https://example.com/og"

    def test_source_url_none_when_absent(self) -> None:
        html = "<html><head></head></html>"
        meta = extract_html_metadata(html)
        assert meta["source_url"] is None

    def test_real_substack_sample_metadata(self) -> None:
        html = _skip_if_no_sample()
        meta = extract_html_metadata(html)
        # Spotify サンプルの既知の値
        assert meta["title"] is not None
        assert "Spotify" in meta["title"]
        # canonical は substack.com/home/post/p-xxx になっている (rev 3 で確認済)
        assert meta["source_url"] is not None
        assert "substack.com" in meta["source_url"]
        # article:published_time は Substack では出力されない
        assert meta["published_at"] is None


class TestExtractTextDeduplication:
    """_extract_text 経由のテキスト抽出で、ネストしたブロック要素が
    重複抽出されないこと (2026-04-11 発覚の既存バグ回帰防止)
    """

    def test_li_with_nested_p_is_not_duplicated(self) -> None:
        html = """
        <html><body><div class="body">
          <h2>Test</h2>
          <ul>
            <li><p>First item text</p></li>
            <li><p>Second item text</p></li>
          </ul>
        </div></body></html>
        """
        article = extract_article(title="t", url="u", published="p", html=html)
        section = article.sections[0]
        assert section.content.count("First item text") == 1
        assert section.content.count("Second item text") == 1

    def test_blockquote_with_nested_p_is_not_duplicated(self) -> None:
        html = """
        <html><body><div class="body">
          <h2>Test</h2>
          <blockquote><p>Quoted paragraph</p></blockquote>
        </div></body></html>
        """
        article = extract_article(title="t", url="u", published="p", html=html)
        section = article.sections[0]
        assert section.content.count("Quoted paragraph") == 1

    def test_plain_p_still_extracted(self) -> None:
        html = """
        <html><body><div class="body">
          <h2>Test</h2>
          <p>Para A</p>
          <p>Para B</p>
        </div></body></html>
        """
        article = extract_article(title="t", url="u", published="p", html=html)
        section = article.sections[0]
        assert "Para A" in section.content
        assert "Para B" in section.content

    def test_plain_li_without_nested_p_still_extracted(self) -> None:
        html = """
        <html><body><div class="body">
          <h2>Test</h2>
          <ul>
            <li>Short item A</li>
            <li>Short item B</li>
          </ul>
        </div></body></html>
        """
        article = extract_article(title="t", url="u", published="p", html=html)
        section = article.sections[0]
        assert section.content.count("Short item A") == 1
        assert section.content.count("Short item B") == 1

    def test_real_substack_sample_no_duplication(self) -> None:
        """実サンプルで Section 2 (Rings of Exposure) が重複抽出されないこと。
        バグ発見時の挙動: "The first ring is" が 2 回出ていた。
        """
        html = _skip_if_no_sample()
        body = isolate_article_body(html)
        article = extract_article(title="t", url="u", published="p", html=body)
        # Section 2 = Rings of Exposure (セクション番号はサンプル依存)
        for section in article.sections:
            if "Rings of Exposure" in section.heading:
                assert section.content.count("The first ring is") == 1
                assert section.content.count("The second ring is") == 1
                break
        else:
            pytest.fail("'Rings of Exposure' セクションが見つからない")
