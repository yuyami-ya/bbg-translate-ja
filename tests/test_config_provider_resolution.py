"""Config.resolved_provider() / resolved_translator() のユニットテスト"""
import pytest

from bbtg_digest.config import Config, ConfigError


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """API キー関連の環境変数をすべて外した状態で始める"""
    for key in (
        "GOOGLE_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GOOGLE_TRANSLATE_API_KEY",
        "BBTG_PROVIDER",
        "BBTG_TRANSLATOR",
    ):
        monkeypatch.delenv(key, raising=False)


class TestResolvedProvider:
    def test_google_api_key_selects_gemini(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_API_KEY", "dummy-google-key")
        assert Config.resolved_provider() == "gemini"

    def test_anthropic_api_key_selects_claude(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-anthropic-key")
        assert Config.resolved_provider() == "claude"

    def test_openai_api_key_selects_openai(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "dummy-openai-key")
        assert Config.resolved_provider() == "openai"

    def test_priority_google_over_anthropic(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_API_KEY", "dummy-google-key")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-anthropic-key")
        assert Config.resolved_provider() == "gemini"

    def test_priority_anthropic_over_openai(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-anthropic-key")
        monkeypatch.setenv("OPENAI_API_KEY", "dummy-openai-key")
        assert Config.resolved_provider() == "claude"

    def test_no_api_key_with_claude_cli_selects_claude_code(self, monkeypatch):
        monkeypatch.setattr(
            "bbtg_digest.config.shutil.which",
            lambda cmd: "/usr/local/bin/claude" if cmd == "claude" else None,
        )
        assert Config.resolved_provider() == "claude-code"

    def test_no_api_key_and_no_claude_cli_raises(self, monkeypatch):
        monkeypatch.setattr("bbtg_digest.config.shutil.which", lambda cmd: None)
        with pytest.raises(ConfigError, match="API キーが設定されていません"):
            Config.resolved_provider()

    def test_empty_string_api_key_is_ignored(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_API_KEY", "   ")
        monkeypatch.setattr(
            "bbtg_digest.config.shutil.which",
            lambda cmd: "/usr/local/bin/claude" if cmd == "claude" else None,
        )
        # 空文字扱いで gemini はスキップされ claude-code にフォールバック
        assert Config.resolved_provider() == "claude-code"


class TestFromEnv:
    def test_explicit_bbtg_provider_overrides_auto(self, monkeypatch, chdir_tmp):
        monkeypatch.setenv("BBTG_PROVIDER", "openai")
        monkeypatch.setenv("GOOGLE_API_KEY", "dummy-google-key")
        monkeypatch.setenv("BBTG_TRANSLATOR", "llm")
        config = Config.from_env()
        assert config.provider == "openai"

    def test_no_bbtg_provider_auto_resolves_gemini(self, monkeypatch, chdir_tmp):
        monkeypatch.setenv("GOOGLE_API_KEY", "dummy-google-key")
        monkeypatch.setenv("BBTG_TRANSLATOR", "llm")
        config = Config.from_env()
        assert config.provider == "gemini"

    def test_no_bbtg_provider_no_api_key_raises(self, monkeypatch, chdir_tmp):
        monkeypatch.setenv("BBTG_TRANSLATOR", "llm")
        monkeypatch.setattr("bbtg_digest.config.shutil.which", lambda cmd: None)
        with pytest.raises(ConfigError):
            Config.from_env()


class TestResolvedTranslator:
    def test_google_translate_api_key_selects_google_v2(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_TRANSLATE_API_KEY", "dummy-gct-key")
        assert Config.resolved_translator() == "google-v2"

    def test_no_translate_key_falls_back_to_llm(self, monkeypatch):
        assert Config.resolved_translator() == "llm"

    def test_empty_translate_key_is_ignored(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_TRANSLATE_API_KEY", "   ")
        assert Config.resolved_translator() == "llm"

    def test_gct_key_does_not_conflict_with_gemini_key(self, monkeypatch):
        """GOOGLE_API_KEY (Gemini 用) は resolved_translator() に影響しない"""
        monkeypatch.setenv("GOOGLE_API_KEY", "gemini-key")
        assert Config.resolved_translator() == "llm"


class TestFromEnvWithTranslator:
    def test_auto_detect_google_v2_when_translate_key_present(
        self, monkeypatch, chdir_tmp
    ):
        monkeypatch.setenv("GOOGLE_TRANSLATE_API_KEY", "dummy-gct-key")
        # LLM キーは一切無い
        config = Config.from_env()
        assert config.translator == "google-v2"
        # google-v2 経路では provider を解決しない
        assert config.provider == ""

    def test_explicit_bbtg_translator_overrides_auto(self, monkeypatch, chdir_tmp):
        monkeypatch.setenv("GOOGLE_TRANSLATE_API_KEY", "dummy-gct-key")
        monkeypatch.setenv("GOOGLE_API_KEY", "dummy-gemini-key")
        monkeypatch.setenv("BBTG_TRANSLATOR", "llm")
        config = Config.from_env()
        assert config.translator == "llm"
        # llm 経路は LLM プロバイダーを解決する
        assert config.provider == "gemini"

    def test_google_v2_path_does_not_require_llm_keys(
        self, monkeypatch, chdir_tmp
    ):
        """GOOGLE_TRANSLATE_API_KEY だけあれば、Gemini や claude キー不在でも
        from_env() は成功する
        """
        monkeypatch.setenv("GOOGLE_TRANSLATE_API_KEY", "dummy-gct-key")
        monkeypatch.setattr("bbtg_digest.config.shutil.which", lambda cmd: None)
        config = Config.from_env()
        assert config.translator == "google-v2"
        assert config.provider == ""

    def test_llm_path_with_no_keys_still_raises(self, monkeypatch, chdir_tmp):
        """translator=llm で LLM キーも claude CLI も無ければ ConfigError"""
        monkeypatch.setenv("BBTG_TRANSLATOR", "llm")
        monkeypatch.setattr("bbtg_digest.config.shutil.which", lambda cmd: None)
        with pytest.raises(ConfigError):
            Config.from_env()


@pytest.fixture
def chdir_tmp(tmp_path, monkeypatch):
    """.env ファイルの誤読み込みを防ぐため一時ディレクトリに移動する"""
    monkeypatch.chdir(tmp_path)
    return tmp_path
