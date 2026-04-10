"""cli._build_processor の経路選択テスト

Config.translator の値によって LLM 経路 / TranslationProvider 経路が
適切に選ばれることを検証する。実 API は叩かず、create_provider と
create_translator をフェイクに差し替える。
"""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from bbtg_digest import cli
from bbtg_digest.config import Config
from bbtg_digest.translator.processor import TranslationProcessor


@dataclass
class _FakeLLM:
    name: str = "fake-llm"

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        return "ok"


@dataclass
class _FakeTranslator:
    name: str = "google-v2"

    def translate_text(
        self,
        text: str,
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: str = "text",
    ) -> str:
        return text

    def translate_batch(
        self,
        texts: list[str],
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: str = "text",
    ) -> list[str]:
        return list(texts)


def test_build_processor_llm_path(monkeypatch):
    """translator='llm' なら LLM プロバイダー経由の processor が作られる"""
    monkeypatch.setattr(cli, "create_provider", lambda name, model: _FakeLLM())

    config = Config(provider="gemini", translator="llm")
    processor = cli._build_processor(config)

    assert isinstance(processor, TranslationProcessor)
    # LLM 経路: client が埋まり translator_provider は None
    assert processor._client is not None
    assert processor._translator_provider is None


def test_build_processor_google_v2_path(monkeypatch):
    """translator='google-v2' なら TranslationProvider 経由の processor が作られる"""
    monkeypatch.setattr(cli, "create_translator", lambda name: _FakeTranslator())

    config = Config(provider="", translator="google-v2")
    processor = cli._build_processor(config)

    assert isinstance(processor, TranslationProcessor)
    # TranslationProvider 経路: translator_provider が埋まり client は None
    assert processor._client is None
    assert processor._translator_provider is not None
    assert processor._translator_provider.name == "google-v2"


def test_build_processor_respects_concurrency_override(monkeypatch):
    monkeypatch.setattr(cli, "create_translator", lambda name: _FakeTranslator())

    config = Config(translator="google-v2", concurrency=2)
    processor = cli._build_processor(config)

    assert processor._resolve_max_workers() == 2


def test_build_processor_google_v2_concurrency_default(monkeypatch):
    """concurrency 未指定なら google-v2 の既定 (8) が使われる"""
    monkeypatch.setattr(cli, "create_translator", lambda name: _FakeTranslator())

    config = Config(translator="google-v2")
    processor = cli._build_processor(config)

    assert processor._resolve_max_workers() == 8


def test_build_processor_unknown_translator_raises(monkeypatch):
    """未知のバックエンド名は create_translator が ValueError を返す"""
    config = Config(translator="unknown-backend")
    with pytest.raises(ValueError, match="不明な翻訳バックエンド"):
        cli._build_processor(config)


class TestEffectiveBackendName:
    """metadata.json の ``provider`` フィールド記録用の分岐テスト"""

    def test_gct_path_prefers_translator_over_provider(self):
        """GCT 経路では BBTG_PROVIDER の値より translator 名が優先される

        .env に ``BBTG_PROVIDER=gemini`` が残ったまま GCT を使っても
        metadata に ``"gemini"`` と誤記しない。
        """
        config = Config(provider="gemini", translator="google-v2")
        assert cli._effective_backend_name(config) == "google-v2"

    def test_llm_path_uses_provider(self):
        config = Config(provider="gemini", translator="llm")
        assert cli._effective_backend_name(config) == "gemini"

    def test_llm_path_falls_back_to_translator_if_no_provider(self):
        config = Config(provider="", translator="llm")
        assert cli._effective_backend_name(config) == "llm"

    def test_gct_only_no_provider(self):
        config = Config(provider="", translator="google-v2")
        assert cli._effective_backend_name(config) == "google-v2"
