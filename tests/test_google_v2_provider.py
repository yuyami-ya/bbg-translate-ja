"""GoogleTranslateV2Provider の単体テスト

requests.Session を duck-typed なフェイクに差し替え、HTTP 呼び出しを
一切行わずにバッチ分割・エラーハンドリング・エンティティ解除を検証する。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
import requests

from bbtg_digest.translator.translators.base import TranslationError
from bbtg_digest.translator.translators.google_v2 import (
    GoogleTranslateV2Provider,
)


@dataclass
class _FakeResponse:
    status_code: int = 200
    payload: dict[str, Any] | None = None
    text: str = ""

    def json(self) -> dict[str, Any]:
        if self.payload is None:
            raise ValueError("no payload")
        return self.payload


@dataclass
class _FakeSession:
    responses: list[_FakeResponse] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)
    raise_exc: Exception | None = None

    def post(self, url, *, params=None, json=None, timeout=None):
        self.calls.append(
            {
                "url": url,
                "params": params,
                "json": json,
                "timeout": timeout,
            }
        )
        if self.raise_exc is not None:
            raise self.raise_exc
        if not self.responses:
            raise AssertionError("no mock response configured")
        return self.responses.pop(0)


def _ok_response(translations: list[str]) -> _FakeResponse:
    return _FakeResponse(
        status_code=200,
        payload={
            "data": {
                "translations": [{"translatedText": t} for t in translations]
            }
        },
    )


def test_translate_text_happy_path():
    session = _FakeSession(responses=[_ok_response(["こんにちは世界"])])
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    result = provider.translate_text("Hello world")

    assert result == "こんにちは世界"
    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["params"] == {"key": "K"}
    assert call["json"]["q"] == ["Hello world"]
    assert call["json"]["source"] == "en"
    assert call["json"]["target"] == "ja"
    assert call["json"]["format"] == "text"


def test_translate_batch_preserves_order():
    session = _FakeSession(responses=[_ok_response(["一", "二", "三"])])
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    result = provider.translate_batch(["one", "two", "three"])

    assert result == ["一", "二", "三"]


def test_translate_batch_empty_input():
    session = _FakeSession()
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    assert provider.translate_batch([]) == []
    assert session.calls == []


def test_translate_batch_chunks_by_item_count():
    """128 要素を超える場合、複数リクエストに分割される"""
    session = _FakeSession(
        responses=[
            _ok_response([f"ja-{i}" for i in range(128)]),
            _ok_response([f"ja-{i}" for i in range(128, 130)]),
        ]
    )
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    inputs = [f"text-{i}" for i in range(130)]
    result = provider.translate_batch(inputs)

    assert len(result) == 130
    assert len(session.calls) == 2
    assert len(session.calls[0]["json"]["q"]) == 128
    assert len(session.calls[1]["json"]["q"]) == 2


def test_translate_batch_chunks_by_byte_count():
    """合計 30,000 バイトを超える場合、バイト境界でチャンクが分かれる

    12,000 バイトのテキスト 3 本 = 合計 36,000 バイト。
    2 本で 24,000 バイト、3 本目を足すと 36,000 > 30,000 なので flush される。
    期待チャンク: [2 本] [1 本]
    """
    big = "a" * 12_000
    session = _FakeSession(
        responses=[
            _ok_response(["ja1", "ja2"]),
            _ok_response(["ja3"]),
        ]
    )
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    result = provider.translate_batch([big, big, big])

    assert result == ["ja1", "ja2", "ja3"]
    assert len(session.calls) == 2
    assert len(session.calls[0]["json"]["q"]) == 2
    assert len(session.calls[1]["json"]["q"]) == 1


def test_html_format_entities_are_unescaped():
    session = _FakeSession(
        responses=[_ok_response(["Tom &amp; Jerry&#39;s"])]
    )
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    result = provider.translate_text("Tom & Jerry's", format="html")

    assert result == "Tom & Jerry's"
    assert session.calls[0]["json"]["format"] == "html"


def test_http_error_raises_translation_error():
    session = _FakeSession(
        responses=[_FakeResponse(status_code=403, text="Forbidden")]
    )
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    with pytest.raises(TranslationError) as exc_info:
        provider.translate_text("hello")

    assert "HTTP 403" in str(exc_info.value)
    assert "Forbidden" in str(exc_info.value)


def test_network_error_raises_translation_error():
    session = _FakeSession(raise_exc=requests.ConnectionError("boom"))
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    with pytest.raises(TranslationError) as exc_info:
        provider.translate_text("hello")

    assert "通信に失敗" in str(exc_info.value)


def test_malformed_response_raises_translation_error():
    session = _FakeSession(
        responses=[_FakeResponse(status_code=200, payload={"error": "boom"})]
    )
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    with pytest.raises(TranslationError) as exc_info:
        provider.translate_text("hello")

    assert "レスポンスが想定外" in str(exc_info.value)


def test_response_length_mismatch_raises():
    session = _FakeSession(responses=[_ok_response(["ja1"])])
    provider = GoogleTranslateV2Provider(api_key="K", session=session)

    with pytest.raises(TranslationError) as exc_info:
        provider.translate_batch(["one", "two"])

    assert "不一致" in str(exc_info.value)


def test_empty_api_key_rejected():
    with pytest.raises(ValueError):
        GoogleTranslateV2Provider(api_key="")


def test_name_is_google_v2():
    provider = GoogleTranslateV2Provider(api_key="K")
    assert provider.name == "google-v2"
