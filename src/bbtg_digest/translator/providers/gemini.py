import logging
import time

from google import genai
from google.genai.errors import ClientError, ServerError

logger = logging.getLogger(__name__)

MAX_RETRIES = 3


class GeminiProvider:
    """Google Gemini プロバイダー"""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    @property
    def name(self) -> str:
        return "gemini"

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                logger.info(
                    "Gemini API 呼び出し (試行 %d/%d): model=%s",
                    attempt,
                    MAX_RETRIES,
                    self._model,
                )
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=user_prompt,
                    config=genai.types.GenerateContentConfig(
                        system_instruction=system_prompt,
                    ),
                )
                text = response.text
                logger.info("Gemini API 呼び出し完了: %d 文字", len(text))
                return text
            except (ServerError, ClientError) as e:
                logger.warning(
                    "Gemini API エラー (試行 %d/%d): %s", attempt, MAX_RETRIES, e
                )
                if attempt < MAX_RETRIES:
                    wait = 10 * attempt
                    logger.info("%d 秒待機後にリトライする", wait)
                    time.sleep(wait)
                    continue
                raise
