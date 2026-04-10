from typing import Protocol


class LLMProvider(Protocol):
    """LLM プロバイダーの抽象インターフェース"""

    @property
    def name(self) -> str:
        """プロバイダー名を返す"""
        ...

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        """テキストを生成する"""
        ...
