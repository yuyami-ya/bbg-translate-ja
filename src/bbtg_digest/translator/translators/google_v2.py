"""Google Cloud Translation v2 (Basic) クライアント

API キー 1 本で動作する軽量な翻訳バックエンド。公式 SDK は依存が重いため、
REST エンドポイントを requests で直接叩く方針を採る。

v2 API の仕様 (2026 時点):
- エンドポイント: POST https://translation.googleapis.com/language/translate/v2
- 認証: クエリパラメータ ``key={API_KEY}``
- リクエスト制約: 1 リクエストあたり ``q[]`` は最大 128 要素、本文合計 30,000 バイト
- レスポンス形: ``{"data": {"translations": [{"translatedText": "..."}, ...]}}``

参考: https://cloud.google.com/translate/docs/reference/rest/v2/translate
"""
from __future__ import annotations

import html
import logging
from typing import Any

import requests

from bbtg_digest.translator.translators.base import (
    TranslationError,
    TranslationFormat,
)

logger = logging.getLogger(__name__)

_ENDPOINT = "https://translation.googleapis.com/language/translate/v2"
# v2 API の 1 リクエスト制約。公式ドキュメントでは「q 最大 128 / 本文合計 30,000 バイト」。
_MAX_ITEMS_PER_REQUEST = 128
_MAX_BYTES_PER_REQUEST = 30_000
# HTTP タイムアウト (秒)。LLM より応答が速いので 30s 固定で十分。
_HTTP_TIMEOUT = 30.0


class GoogleTranslateV2Provider:
    """Google Cloud Translate v2 Basic を使った翻訳プロバイダー"""

    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        endpoint: str = _ENDPOINT,
        timeout: float = _HTTP_TIMEOUT,
    ) -> None:
        if not api_key:
            raise ValueError("api_key が空")
        self._api_key = api_key
        self._session = session or requests.Session()
        self._endpoint = endpoint
        self._timeout = timeout

    @property
    def name(self) -> str:
        return "google-v2"

    def translate_text(
        self,
        text: str,
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: TranslationFormat = "text",
    ) -> str:
        results = self.translate_batch(
            [text],
            source_lang=source_lang,
            target_lang=target_lang,
            format=format,
        )
        return results[0]

    def translate_batch(
        self,
        texts: list[str],
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: TranslationFormat = "text",
    ) -> list[str]:
        if not texts:
            return []

        results: list[str] = []
        for chunk in self._chunk_texts(texts):
            results.extend(
                self._translate_chunk(
                    chunk,
                    source_lang=source_lang,
                    target_lang=target_lang,
                    format=format,
                )
            )
        return results

    @staticmethod
    def _chunk_texts(texts: list[str]) -> list[list[str]]:
        """API 制約 (最大 128 要素・合計 30,000 バイト) に沿ってチャンク分割する

        1 要素が単体で 30,000 バイトを超える場合はそのまま 1 チャンクに入れて
        返す (API 側でエラーになるのは呼び出し側の責任で扱う)。
        """
        chunks: list[list[str]] = []
        current: list[str] = []
        current_bytes = 0
        for text in texts:
            size = len(text.encode("utf-8"))
            would_exceed_bytes = current_bytes + size > _MAX_BYTES_PER_REQUEST
            would_exceed_items = len(current) >= _MAX_ITEMS_PER_REQUEST
            if current and (would_exceed_bytes or would_exceed_items):
                chunks.append(current)
                current = []
                current_bytes = 0
            current.append(text)
            current_bytes += size
        if current:
            chunks.append(current)
        return chunks

    def _translate_chunk(
        self,
        chunk: list[str],
        *,
        source_lang: str,
        target_lang: str,
        format: TranslationFormat,
    ) -> list[str]:
        payload = {
            "q": chunk,
            "source": source_lang,
            "target": target_lang,
            "format": format,
        }
        try:
            response = self._session.post(
                self._endpoint,
                params={"key": self._api_key},
                json=payload,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            raise TranslationError(
                f"Google Translate v2 への通信に失敗した: {exc}"
            ) from exc

        if response.status_code != 200:
            body_preview = (response.text or "(no body)")[:500]
            raise TranslationError(
                f"Google Translate v2 エラー: HTTP {response.status_code}: {body_preview}"
            )

        try:
            data: dict[str, Any] = response.json()
            translations = data["data"]["translations"]
        except (ValueError, KeyError, TypeError) as exc:
            raise TranslationError(
                f"Google Translate v2 のレスポンスが想定外: {exc}"
            ) from exc

        if len(translations) != len(chunk):
            raise TranslationError(
                f"Google Translate v2: リクエスト {len(chunk)} 件に対し "
                f"レスポンス {len(translations)} 件 (不一致)"
            )

        # HTML 形式のレスポンスは &#39; 等のエンティティを含む。text 形式でも
        # &amp; が混じることがあるため、ここで一律 unescape しておく。
        return [html.unescape(t["translatedText"]) for t in translations]
