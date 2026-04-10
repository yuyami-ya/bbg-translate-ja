"""cli._resolve_input と _build_article_from_html のテスト"""
import io
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import click
import pytest

from bbtg_digest.cli import (
    _build_article_from_html,
    _resolve_input,
)


class TestResolveInput:
    def test_stdin_dash(self) -> None:
        fake_stdin = io.BytesIO(b"<html><body><p>stdin html</p></body></html>")

        class _Buffered:
            buffer = fake_stdin

        with patch("bbtg_digest.cli.sys.stdin", _Buffered()):
            kind, payload = _resolve_input("-")

        assert kind == "stdin"
        assert "stdin html" in payload

    def test_http_url(self) -> None:
        kind, payload = _resolve_input("http://example.com/post")
        assert kind == "url"
        assert payload == "http://example.com/post"

    def test_https_url(self) -> None:
        kind, payload = _resolve_input("https://blog.bytebytego.com/p/foo")
        assert kind == "url"
        assert payload == "https://blog.bytebytego.com/p/foo"

    def test_existing_file_path(self, tmp_path: Path) -> None:
        html_path = tmp_path / "sample.html"
        html_path.write_text("<html></html>", encoding="utf-8")

        kind, payload = _resolve_input(str(html_path))

        assert kind == "file"
        assert isinstance(payload, Path)
        assert payload == html_path.resolve()

    def test_invalid_input_raises(self, tmp_path: Path) -> None:
        with pytest.raises(click.UsageError, match="URL でもファイルでもない"):
            _resolve_input(str(tmp_path / "nonexistent.html"))

    def test_non_url_non_file_raises(self) -> None:
        with pytest.raises(click.UsageError, match="URL でもファイルでもない"):
            _resolve_input("just-a-random-string")


class TestBuildArticleFromHtml:
    def _minimal_html(self) -> str:
        return """
        <html>
          <head>
            <meta property="og:title" content="元記事のタイトル">
            <link rel="canonical" href="https://substack.com/home/post/p-123">
          </head>
          <body>
            <div class="body">
              <h2>見出し 1</h2>
              <p>本文 1。</p>
              <h2>見出し 2</h2>
              <p>本文 2。</p>
            </div>
          </body>
        </html>
        """

    def test_metadata_extracted_from_html(self, tmp_path: Path) -> None:
        article = _build_article_from_html(
            html=self._minimal_html(),
            base_dir=tmp_path,
            cli_title=None,
            cli_published_at=None,
            cli_source_url=None,
            file_mtime=None,
            fallback_source_url=None,
        )

        assert article.title == "元記事のタイトル"
        assert article.url == "https://substack.com/home/post/p-123"
        assert len(article.sections) == 2
        assert article.source_dir == tmp_path

    def test_cli_title_overrides(self, tmp_path: Path) -> None:
        article = _build_article_from_html(
            html=self._minimal_html(),
            base_dir=None,
            cli_title="CLI 指定タイトル",
            cli_published_at=None,
            cli_source_url=None,
            file_mtime=None,
            fallback_source_url=None,
        )
        assert article.title == "CLI 指定タイトル"

    def test_cli_source_url_overrides(self, tmp_path: Path) -> None:
        article = _build_article_from_html(
            html=self._minimal_html(),
            base_dir=None,
            cli_title=None,
            cli_published_at=None,
            cli_source_url="https://blog.bytebytego.com/p/original",
            file_mtime=None,
            fallback_source_url=None,
        )
        assert article.url == "https://blog.bytebytego.com/p/original"

    def test_file_mtime_fallback_for_published(self, tmp_path: Path) -> None:
        mtime = datetime(2026, 4, 9, 12, 0, 0, tzinfo=timezone.utc)
        article = _build_article_from_html(
            html="<html><head></head><body></body></html>",
            base_dir=None,
            cli_title=None,
            cli_published_at=None,
            cli_source_url=None,
            file_mtime=mtime,
            fallback_source_url=None,
        )
        assert article.published.startswith("2026-04-09")

    def test_fallback_source_url_used_when_no_metadata(self) -> None:
        article = _build_article_from_html(
            html="<html><head></head><body></body></html>",
            base_dir=None,
            cli_title=None,
            cli_published_at=None,
            cli_source_url=None,
            file_mtime=None,
            fallback_source_url="local-file:/tmp/foo.html",
        )
        assert article.url == "local-file:/tmp/foo.html"

    def test_published_at_override(self, tmp_path: Path) -> None:
        article = _build_article_from_html(
            html=self._minimal_html(),
            base_dir=None,
            cli_title=None,
            cli_published_at="2025-12-31T00:00:00+00:00",
            cli_source_url=None,
            file_mtime=None,
            fallback_source_url=None,
        )
        assert article.published == "2025-12-31T00:00:00+00:00"

    def test_title_fallback_to_untitled(self) -> None:
        article = _build_article_from_html(
            html="<html><head></head><body></body></html>",
            base_dir=None,
            cli_title=None,
            cli_published_at=None,
            cli_source_url=None,
            file_mtime=None,
            fallback_source_url=None,
        )
        assert article.title == "Untitled"


class TestTranslateCommand:
    """click の Invocation レベルでの動作確認"""

    def test_missing_input_returns_error(self) -> None:
        from click.testing import CliRunner
        from bbtg_digest.cli import main

        runner = CliRunner()
        result = runner.invoke(main, ["translate"])
        assert result.exit_code != 0
        assert "Missing argument" in result.output or "INPUT" in result.output

    def test_argless_shows_help(self) -> None:
        from click.testing import CliRunner
        from bbtg_digest.cli import main

        runner = CliRunner()
        result = runner.invoke(main, [])
        # サブコマンド無しでは help 相当の表示 (translate が存在する)
        assert "translate" in result.output

    def test_invalid_input_shows_error(self, tmp_path: Path) -> None:
        from click.testing import CliRunner
        from bbtg_digest.cli import main

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["translate", str(tmp_path / "nonexistent.html"), "--dry-run"],
        )
        assert result.exit_code != 0
        assert "URL でもファイルでもない" in result.output

    def test_dry_run_with_inline_html_file(self, tmp_path: Path, monkeypatch) -> None:
        """ファイル経由 + dry-run で Article がパースできることを確認"""
        # API キーをすべて設定 (Config.from_env が通るよう最低限)
        monkeypatch.setenv("GOOGLE_API_KEY", "dummy-for-test")

        html = """
        <html>
          <head>
            <meta property="og:title" content="テスト記事">
          </head>
          <body>
            <div class="body">
              <h2>見出し</h2>
              <p>本文。</p>
            </div>
          </body>
        </html>
        """
        html_path = tmp_path / "article.html"
        html_path.write_text(html, encoding="utf-8")

        from click.testing import CliRunner
        from bbtg_digest.cli import main

        runner = CliRunner()
        result = runner.invoke(
            main,
            ["translate", str(html_path), "--dry-run"],
        )
        assert result.exit_code == 0, result.output
        assert "テスト記事" in result.output
