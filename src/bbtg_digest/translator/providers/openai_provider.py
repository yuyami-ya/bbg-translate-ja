import logging

from openai import OpenAI

logger = logging.getLogger(__name__)


class OpenAIProvider:
    """OpenAI プロバイダー"""

    def __init__(self, api_key: str, model: str = "gpt-4o") -> None:
        self._client = OpenAI(api_key=api_key)
        self._model = model

    @property
    def name(self) -> str:
        return "openai"

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        logger.debug("OpenAI API 呼び出し開始: model=%s", self._model)
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )
        text = response.choices[0].message.content
        logger.debug("OpenAI API 呼び出し完了: %d 文字", len(text))
        return text
