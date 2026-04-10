import logging
import os
from pathlib import Path

from bbtg_digest.translator.providers.base import LLMProvider

logger = logging.getLogger(__name__)

# プロバイダー名とデフォルトモデルの対応
DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4o",
    "claude": "claude-sonnet-4-20250514",
    "claude-code": "claude-sonnet-4-20250514",
}


def create_provider(provider_name: str, model: str | None = None) -> LLMProvider:
    """プロバイダー名からインスタンスを生成する"""
    # .env を読み込む
    _load_env()

    resolved_model = model or DEFAULT_MODELS.get(provider_name, "")

    if provider_name == "gemini":
        from bbtg_digest.translator.providers.gemini import GeminiProvider
        api_key = os.environ.get("GOOGLE_API_KEY", "")
        if not api_key:
            raise ValueError("GOOGLE_API_KEY が設定されていない")
        return GeminiProvider(api_key=api_key, model=resolved_model)

    elif provider_name == "openai":
        from bbtg_digest.translator.providers.openai_provider import OpenAIProvider
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            raise ValueError("OPENAI_API_KEY が設定されていない")
        return OpenAIProvider(api_key=api_key, model=resolved_model)

    elif provider_name == "claude":
        from bbtg_digest.translator.providers.claude import ClaudeProvider
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY が設定されていない")
        return ClaudeProvider(api_key=api_key, model=resolved_model)

    elif provider_name == "claude-code":
        from bbtg_digest.translator.providers.claude_code import ClaudeCodeProvider
        return ClaudeCodeProvider(model=resolved_model)

    else:
        raise ValueError(f"不明なプロバイダー: {provider_name}")


def _load_env() -> None:
    """環境変数を .env から読み込む"""
    env_path = Path(".env")
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())


class TranslatorClient:
    """LLM プロバイダーを使った翻訳クライアント"""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    @property
    def provider_name(self) -> str:
        return self._provider.name

    def translate(self, system_prompt: str, user_prompt: str) -> str:
        """テキストを生成する"""
        return self._provider.generate(system_prompt, user_prompt)
