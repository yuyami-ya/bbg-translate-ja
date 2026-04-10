"""画像バイト列取得ヘルパー。リモート URL とローカルファイルの両方に対応する"""
import logging
import mimetypes
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "bbtg-digest/1.0"
REQUEST_TIMEOUT_SEC = 30


class ImageFetchError(Exception):
    """画像の取得に失敗した場合に送出する例外"""


def fetch_image_bytes(
    image_src: str, base_dir: Path | None = None
) -> tuple[bytes, str]:
    """画像を取得してバイト列と MIME タイプを返す

    Args:
        image_src: 画像の場所。以下のいずれかを受け付ける。
            - http:// または https:// で始まる URL
            - 絶対パスのローカルファイル
            - base_dir からの相対パスのローカルファイル (base_dir が必須)
        base_dir: 相対パスを解決する基準ディレクトリ。None の場合は相対パスを受け付けない。

    Returns:
        (bytes, mime_type) のタプル。mime_type は mimetypes.guess_type の結果、
        画像として識別できない場合は "image/png" をフォールバックとする。

    Raises:
        ImageFetchError: 取得に失敗した場合。
    """
    if image_src.startswith(("http://", "https://")):
        return _fetch_remote(image_src)
    return _fetch_local(image_src, base_dir)


def _guess_image_mime(name: str) -> str:
    """mimetypes の結果が image/* でなければ image/png にフォールバックする"""
    mime_type = mimetypes.guess_type(name)[0]
    if mime_type and mime_type.startswith("image/"):
        return mime_type
    return "image/png"


def _fetch_remote(url: str) -> tuple[bytes, str]:
    logger.debug("リモート画像取得: %s", url)
    try:
        request = Request(url, headers={"User-Agent": USER_AGENT})
        with urlopen(request, timeout=REQUEST_TIMEOUT_SEC) as response:
            data = response.read()
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ImageFetchError(f"リモート画像の取得に失敗した: {url}: {exc}") from exc

    return data, _guess_image_mime(url)


def _fetch_local(image_src: str, base_dir: Path | None) -> tuple[bytes, str]:
    path = Path(image_src)
    if not path.is_absolute():
        if base_dir is None:
            raise ImageFetchError(
                f"相対パス画像に base_dir が指定されていない: {image_src}"
            )
        path = (base_dir / image_src).resolve()

    if not path.is_file():
        raise ImageFetchError(f"ローカル画像が見つからない: {path}")

    logger.debug("ローカル画像取得: %s", path)
    data = path.read_bytes()
    return data, _guess_image_mime(str(path))
