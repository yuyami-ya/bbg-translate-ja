import logging
import subprocess
import time

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
TIMEOUT_SECONDS = 600


class ClaudeCodeProvider:
    """Claude Code CLI プロバイダー（claude -p を使用）"""

    def __init__(self, model: str = "claude-sonnet-4-20250514") -> None:
        self._model = model

    @property
    def name(self) -> str:
        return "claude-code"

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        prompt = f"{system_prompt}\n\n{user_prompt}"

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                logger.info(
                    "claude CLI 呼び出し (試行 %d/%d): model=%s",
                    attempt, MAX_RETRIES, self._model,
                )
                # OMC フックを無効化して純粋な出力を得る
                env = {**__import__("os").environ, "DISABLE_OMC": "1", "OMC_SKIP_HOOKS": "all"}
                result = subprocess.run(
                    ["claude", "-p", "--model", self._model],
                    input=prompt,
                    capture_output=True,
                    text=True,
                    timeout=TIMEOUT_SECONDS,
                    env=env,
                )

                if result.returncode != 0:
                    stderr = result.stderr.strip()
                    logger.warning("claude CLI エラー (試行 %d): %s", attempt, stderr)
                    if attempt < MAX_RETRIES:
                        time.sleep(5 * attempt)
                        continue
                    raise RuntimeError(f"claude CLI エラー: {stderr}")

                text = result.stdout.strip()
                logger.info("claude CLI 呼び出し完了: %d 文字", len(text))
                return text

            except subprocess.TimeoutExpired:
                logger.warning(
                    "claude CLI タイムアウト (試行 %d/%d, %d秒)",
                    attempt, MAX_RETRIES, TIMEOUT_SECONDS,
                )
                if attempt < MAX_RETRIES:
                    time.sleep(5)
                    continue
                raise RuntimeError(
                    f"claude CLI が {TIMEOUT_SECONDS} 秒以内に応答しなかった"
                )

        raise RuntimeError("claude CLI: 最大リトライ回数に到達")
