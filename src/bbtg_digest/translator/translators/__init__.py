"""純粋翻訳バックエンド (GCT / DeepL 等) 用のパッケージ

LLMProvider と違い、プロンプトではなく「テキスト → 訳したテキスト」の
最小コントラクトを持つ翻訳専用 API 群をまとめる。
"""
from __future__ import annotations

import os
from pathlib import Path

from bbtg_digest.translator.translators.base import (
    TranslationError,
    TranslationFormat,
    TranslationProvider,
)

__all__ = [
    "TranslationError",
    "TranslationFormat",
    "TranslationProvider",
    "create_translator",
]


def _load_env() -> None:
    """環境変数を .env から読み込む (client._load_env と同じ挙動)"""
    env_path = Path(".env")
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())


def create_translator(name: str) -> TranslationProvider:
    """翻訳バックエンド名からインスタンスを生成する

    Args:
        name: バックエンド名。現状は ``"google-v2"`` のみ。

    Raises:
        ValueError: 未知のバックエンド名、または必要な API キーが未設定の場合。
    """
    _load_env()

    if name == "google-v2":
        from bbtg_digest.translator.translators.google_v2 import (
            GoogleTranslateV2Provider,
        )
        api_key = os.environ.get("GOOGLE_TRANSLATE_API_KEY", "").strip()
        if not api_key:
            raise ValueError("GOOGLE_TRANSLATE_API_KEY が設定されていない")
        return GoogleTranslateV2Provider(api_key=api_key)

    raise ValueError(f"不明な翻訳バックエンド: {name}")
