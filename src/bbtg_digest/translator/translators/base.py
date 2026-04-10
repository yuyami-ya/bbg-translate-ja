"""純粋翻訳バックエンドの抽象インターフェース

LLMProvider とは別系統の「テキスト → 訳したテキスト」だけを扱う最小コントラクト。
Google Cloud Translate / DeepL / opus-mt 等の翻訳専用バックエンドを差し込む
ための基底として使う。
"""
from __future__ import annotations

from typing import Literal, Protocol


TranslationFormat = Literal["text", "html"]


class TranslationError(Exception):
    """翻訳バックエンド側で発生したエラー

    HTTP エラー、認証エラー、レート制限、レスポンスのパース失敗を包括する。
    """


class TranslationProvider(Protocol):
    """翻訳バックエンドの抽象プロトコル"""

    @property
    def name(self) -> str:
        """バックエンド名を返す"""
        ...

    def translate_text(
        self,
        text: str,
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: TranslationFormat = "text",
    ) -> str:
        """単一のテキストを翻訳する"""
        ...

    def translate_batch(
        self,
        texts: list[str],
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: TranslationFormat = "text",
    ) -> list[str]:
        """複数のテキストをまとめて翻訳する。順序は入力と一致する。"""
        ...
