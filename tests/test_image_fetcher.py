"""image_fetcher.fetch_image_bytes のユニットテスト"""
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from bbtg_digest.content.image_fetcher import ImageFetchError, fetch_image_bytes


class TestFetchImageBytes:
    def test_local_absolute_path(self, tmp_path: Path) -> None:
        img_path = tmp_path / "sample.png"
        img_path.write_bytes(b"\x89PNG\r\n\x1a\nfake-png-data")

        data, mime = fetch_image_bytes(str(img_path))

        assert data == b"\x89PNG\r\n\x1a\nfake-png-data"
        assert mime == "image/png"

    def test_local_relative_path_with_base_dir(self, tmp_path: Path) -> None:
        files_dir = tmp_path / "article_files"
        files_dir.mkdir()
        img_path = files_dir / "figure1.jpg"
        img_path.write_bytes(b"fake-jpeg-data")

        data, mime = fetch_image_bytes("./article_files/figure1.jpg", base_dir=tmp_path)

        assert data == b"fake-jpeg-data"
        assert mime == "image/jpeg"

    def test_local_relative_path_without_base_dir_raises(self) -> None:
        with pytest.raises(ImageFetchError, match="base_dir が指定されていない"):
            fetch_image_bytes("./foo.png", base_dir=None)

    def test_local_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ImageFetchError, match="見つからない"):
            fetch_image_bytes(str(tmp_path / "nonexistent.png"))

    def test_remote_url(self) -> None:
        mock_response = MagicMock()
        mock_response.read.return_value = b"remote-image-bytes"
        mock_response.__enter__ = lambda self_: self_
        mock_response.__exit__ = lambda *args: None

        with patch(
            "bbtg_digest.content.image_fetcher.urlopen", return_value=mock_response
        ) as mock_urlopen:
            data, mime = fetch_image_bytes("https://example.com/foo.webp")

        assert data == b"remote-image-bytes"
        assert mime == "image/webp"
        mock_urlopen.assert_called_once()
        call_args = mock_urlopen.call_args
        request_obj = call_args.args[0]
        assert request_obj.headers.get("User-agent") == "bbtg-digest/1.0"

    def test_remote_url_http_error_raises(self) -> None:
        from urllib.error import URLError

        with patch(
            "bbtg_digest.content.image_fetcher.urlopen",
            side_effect=URLError("connection refused"),
        ):
            with pytest.raises(ImageFetchError, match="リモート画像の取得に失敗"):
                fetch_image_bytes("https://example.com/foo.png")

    def test_mime_type_fallback(self, tmp_path: Path) -> None:
        img_path = tmp_path / "unknown_ext.bin"
        img_path.write_bytes(b"some bytes")

        data, mime = fetch_image_bytes(str(img_path))

        assert data == b"some bytes"
        assert mime == "image/png"  # フォールバック
