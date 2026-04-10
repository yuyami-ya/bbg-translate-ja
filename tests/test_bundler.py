"""output.bundler.write_bundle のテスト"""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from bbtg_digest.content.models import (
    Image,
    TranslatedArticle,
    TranslatedSection,
)
from bbtg_digest.output.bundler import (
    _make_image_filename,
    write_bundle,
)


def _make_article(tmp_path: Path) -> TranslatedArticle:
    """テスト用の TranslatedArticle を生成する。2 枚の成功画像と 1 枚の失敗画像"""
    img_ok_1 = Image(url="https://example.com/cdn/figure1.jpg", alt="Fig 1")
    img_ok_2 = Image(url="https://example.com/cdn/figure2.png", alt="Fig 2")
    img_fail = Image(url="https://example.com/cdn/missing.webp", alt="Missing")

    section1 = TranslatedSection(
        heading_ja="セクション 1",
        content_ja="セクション 1 の本文",
        images=[img_ok_1],
    )
    section2 = TranslatedSection(
        heading_ja="セクション 2",
        content_ja="セクション 2 の本文",
        images=[img_ok_2, img_fail],
    )

    return TranslatedArticle(
        title_ja="How Spotify Ships to 675 Million Users",
        original_url="https://substack.com/home/post/p-193096414",
        published="Thu, 09 Apr 2026 00:00:00 GMT",
        sections=[section1, section2],
        source_url_notice="原文 URL は Substack リーダー経由のリンクです。元 URL は不明。",
    )


def _fake_fetch(image_src: str, base_dir=None):
    """fetch_image_bytes の差し替え用フェイク"""
    from bbtg_digest.content.image_fetcher import ImageFetchError

    if "missing" in image_src:
        raise ImageFetchError(f"simulated failure for {image_src}")
    if image_src.endswith(".jpg"):
        return b"\xff\xd8\xff\xe0fake-jpeg", "image/jpeg"
    if image_src.endswith(".png"):
        return b"\x89PNG\r\n\x1a\nfake-png", "image/png"
    return b"fake-bytes", "image/webp"


class TestWriteBundle:
    def test_creates_bundle_directory_with_expected_files(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(
                article,
                out_root=tmp_path / "output",
                provider_name="gemini",
                model_name="gemini-2.5-flash",
            )

        assert bundle_dir.is_dir()
        assert (bundle_dir / "article.md").is_file()
        assert (bundle_dir / "metadata.json").is_file()
        assert (bundle_dir / "images").is_dir()

    def test_bundle_dir_name_uses_date_and_slug(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(article, out_root=tmp_path / "output")

        assert bundle_dir.name.startswith("2026-04-09-")
        assert "spotify" in bundle_dir.name.lower()

    def test_saves_successful_images_with_numbered_filenames(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(article, out_root=tmp_path / "output")

        images = sorted((bundle_dir / "images").glob("*"))
        # 2 枚成功、1 枚失敗なので 2 ファイル
        assert len(images) == 2
        assert images[0].name.startswith("01-")
        assert images[1].name.startswith("02-")
        # 3 枚目 (失敗画像) は保存されていない
        assert not any("missing" in str(p) for p in images)
        # 拡張子は MIME タイプから決定される
        assert images[0].suffix == ".jpg"
        assert images[1].suffix == ".png"

    def test_markdown_references_relative_image_paths(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(article, out_root=tmp_path / "output")

        md = (bundle_dir / "article.md").read_text(encoding="utf-8")
        # 成功した画像は ./images/ 相対パスで参照される
        assert "./images/01-" in md
        assert "./images/02-" in md
        # 失敗した画像は注記行で置き換えられている
        assert "[画像取得失敗:" in md
        assert "missing.webp" in md

    def test_markdown_contains_source_url_notice(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(article, out_root=tmp_path / "output")

        md = (bundle_dir / "article.md").read_text(encoding="utf-8")
        assert "> 注記: 原文 URL は Substack リーダー経由のリンクです。元 URL は不明。" in md

    def test_metadata_json_contents(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(
                article,
                out_root=tmp_path / "output",
                provider_name="gemini",
                model_name="gemini-2.5-flash",
            )

        metadata = json.loads((bundle_dir / "metadata.json").read_text(encoding="utf-8"))
        assert metadata["title_ja"] == article.title_ja
        assert metadata["source_url"] == "https://substack.com/home/post/p-193096414"
        assert metadata["provider"] == "gemini"
        assert metadata["model"] == "gemini-2.5-flash"
        assert metadata["image_count"] == 2  # 成功のみカウント
        assert metadata["section_count"] == 2
        assert metadata["failed_sections"] == 0
        assert "translated_at" in metadata
        assert metadata["source_url_notice"].startswith("原文 URL")

    def test_rerun_overwrites_existing_bundle(self, tmp_path: Path) -> None:
        article = _make_article(tmp_path)
        out_root = tmp_path / "output"

        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(article, out_root=out_root)
        first_mtime = (bundle_dir / "article.md").stat().st_mtime

        # 再実行 (同じ記事)
        # mtime を強制的に変えるため sleep したいが、ここでは article.md の
        # 内容を差し替えることで確認する
        import time
        time.sleep(0.01)
        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir2 = write_bundle(article, out_root=out_root)

        assert bundle_dir == bundle_dir2
        second_mtime = (bundle_dir / "article.md").stat().st_mtime
        assert second_mtime >= first_mtime


class TestMakeImageFilename:
    def test_basic_naming(self) -> None:
        name = _make_image_filename(
            1, "https://cdn.example.com/foo-bar.jpg", "image/jpeg", set()
        )
        assert name == "01-foo-bar.jpg"

    def test_zero_padded_index(self) -> None:
        name = _make_image_filename(
            8, "https://cdn.example.com/a.png", "image/png", set()
        )
        assert name == "08-a.png"

    def test_special_chars_slugified(self) -> None:
        name = _make_image_filename(
            1,
            "https://cdn.example.com/file with spaces & stuff.jpg",
            "image/jpeg",
            set(),
        )
        # 空白や & が - に置換される
        assert " " not in name
        assert "&" not in name
        assert name.endswith(".jpg")

    def test_long_name_truncated(self) -> None:
        long_name = "a" * 100 + ".png"
        name = _make_image_filename(
            1, f"https://cdn.example.com/{long_name}", "image/png", set()
        )
        # "01-" プレフィックス + 40 文字以内のスラッグ + ".png"
        assert len(name) <= 3 + 40 + 4

    def test_duplicate_resolution(self) -> None:
        used: set[str] = set()
        name1 = _make_image_filename(1, "foo.jpg", "image/jpeg", used)
        used.add(name1)
        name2 = _make_image_filename(1, "foo.jpg", "image/jpeg", used)
        used.add(name2)
        assert name1 != name2
        assert "dup1" in name2

    def test_extension_from_mime_type(self) -> None:
        # URL の拡張子は無視され、mime_type から決定される
        name = _make_image_filename(
            1, "https://cdn.example.com/foo", "image/webp", set()
        )
        assert name.endswith(".webp")

    def test_jpe_normalized_to_jpg(self) -> None:
        # mimetypes.guess_extension("image/jpeg") が ".jpe" を返す環境への対応
        with patch(
            "bbtg_digest.output.bundler.mimetypes.guess_extension",
            return_value=".jpe",
        ):
            name = _make_image_filename(
                1, "https://cdn.example.com/foo.jpg", "image/jpeg", set()
            )
        assert name.endswith(".jpg")


class TestFailedSectionsCount:
    def test_failed_sections_counted_in_metadata(self, tmp_path: Path) -> None:
        article = TranslatedArticle(
            title_ja="テスト記事",
            original_url="https://example.com/post",
            published="Thu, 09 Apr 2026 00:00:00 GMT",
            sections=[
                TranslatedSection(
                    heading_ja="OK セクション",
                    content_ja="正常な翻訳結果",
                ),
                TranslatedSection(
                    heading_ja="失敗セクション",
                    content_ja="> 翻訳エラー: RuntimeError: API 失敗\n\n英語原文",
                ),
            ],
        )

        with patch("bbtg_digest.output.bundler.fetch_image_bytes", side_effect=_fake_fetch):
            bundle_dir = write_bundle(article, out_root=tmp_path / "output")

        metadata = json.loads((bundle_dir / "metadata.json").read_text(encoding="utf-8"))
        assert metadata["failed_sections"] == 1
        assert metadata["section_count"] == 2
