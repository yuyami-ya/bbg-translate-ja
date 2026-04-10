import logging

from anthropic import Anthropic

logger = logging.getLogger(__name__)


class ClaudeProvider:
    """Claude API プロバイダー（API キー使用）"""

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514") -> None:
        self._client = Anthropic(api_key=api_key)
        self._model = model

    @property
    def name(self) -> str:
        return "claude"

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        logger.info("Claude API 呼び出し開始: model=%s", self._model)
        response = self._client.messages.create(
            model=self._model,
            max_tokens=4096,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text = response.content[0].text
        logger.info("Claude API 呼び出し完了: %d 文字", len(text))
        return text
