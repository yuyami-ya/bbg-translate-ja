import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(Exception):
    """設定に関するエラー"""


def _parse_concurrency(raw: str) -> int | None:
    """BBTG_CONCURRENCY 環境変数の値を int に変換する。不正値や空文字は None 扱い"""
    value = raw.strip()
    if not value:
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    if parsed < 1:
        return None
    return parsed


@dataclass
class Config:
    """アプリケーション設定"""
    provider: str = ""
    model: str = ""
    output_dir: Path = field(default_factory=lambda: Path("./output"))
    feed_url: str = "https://blog.bytebytego.com/feed"
    verbose: bool = False
    # セクション翻訳の並列度。None の場合はプロバイダー毎の既定テーブルから選ばれる。
    concurrency: int | None = None
    # 翻訳バックエンド種別。"google-v2" または "llm"。
    # "llm" の時だけ従来の LLM プロバイダー (provider) が必要。
    translator: str = ""

    @classmethod
    def from_env(cls) -> "Config":
        """環境変数から設定を生成する

        BBTG_TRANSLATOR が未指定の場合は resolved_translator() で自動判定する。
        解決結果が "llm" の時だけ BBTG_PROVIDER / API キーが必要になる。
        BBTG_CONCURRENCY が指定されていれば並列度として反映する。
        """
        # .env ファイルがあれば読み込む
        env_path = Path(".env")
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, _, value = line.partition("=")
                    os.environ.setdefault(key.strip(), value.strip())

        config = cls(
            provider=os.environ.get("BBTG_PROVIDER", "").strip(),
            model=os.environ.get("BBTG_MODEL", ""),
            output_dir=Path(os.environ.get("BBTG_OUTPUT_DIR", "./output")),
            feed_url=os.environ.get("BBTG_FEED_URL", "https://blog.bytebytego.com/feed"),
            concurrency=_parse_concurrency(os.environ.get("BBTG_CONCURRENCY", "")),
            translator=os.environ.get("BBTG_TRANSLATOR", "").strip(),
        )

        if not config.translator:
            config.translator = cls.resolved_translator()

        # LLM プロバイダーの解決は translator=llm の時だけ必要。
        # GCT 等の純粋翻訳バックエンドを使う場合は API キーが無くても通す。
        if config.translator == "llm" and not config.provider:
            config.provider = cls.resolved_provider()

        return config

    @classmethod
    def resolved_translator(cls) -> str:
        """環境変数から使用する翻訳バックエンドを自動判定する

        優先順位:
        1. ``GOOGLE_TRANSLATE_API_KEY`` が設定されていれば ``"google-v2"``
        2. それ以外は ``"llm"`` (従来の LLM 経路にフォールバック)

        この解決は常に成功する。LLM 経路で実際に API キーが無い場合は
        ``resolved_provider()`` が後段で ConfigError を送出する。
        """
        if os.environ.get("GOOGLE_TRANSLATE_API_KEY", "").strip():
            return "google-v2"
        return "llm"

    @classmethod
    def resolved_provider(cls) -> str:
        """環境変数と実行環境から使用するプロバイダーを自動判定する

        優先順位:
        1. GOOGLE_API_KEY が設定されていれば gemini (Vision 対応で既定モデルが安価)
        2. ANTHROPIC_API_KEY が設定されていれば claude
        3. OPENAI_API_KEY が設定されていれば openai
        4. claude コマンドがパスに存在すれば claude-code (API キー不要のフォールバック)
        5. いずれも無ければ ConfigError を送出する

        Raises:
            ConfigError: API キーも claude CLI も無い場合。
        """
        if os.environ.get("GOOGLE_API_KEY", "").strip():
            return "gemini"
        if os.environ.get("ANTHROPIC_API_KEY", "").strip():
            return "claude"
        if os.environ.get("OPENAI_API_KEY", "").strip():
            return "openai"
        if shutil.which("claude"):
            return "claude-code"
        raise ConfigError(
            "API キーが設定されていません。"
            ".env に GOOGLE_API_KEY / ANTHROPIC_API_KEY / OPENAI_API_KEY のいずれかを設定するか、"
            "claude CLI をインストールしてください。"
        )
