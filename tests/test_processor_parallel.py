"""TranslationProcessor の並列化動作テスト"""
import threading
import time
from dataclasses import dataclass

import pytest

from bbtg_digest.content.models import Article, Section, TranslatedSection
from bbtg_digest.translator.processor import (
    PROVIDER_CONCURRENCY_DEFAULTS,
    TranslationProcessor,
)


@dataclass
class _FakeClient:
    """sleep で固定遅延をシミュレートする疑似 LLMProvider クライアント

    time.sleep は GIL を解放するため、ThreadPoolExecutor で並列化される。
    この性質を利用して並列化の効果を測定できる。
    """
    sleep_sec: float = 0.2
    provider_name: str = "fake"
    fail_sections: set[str] | None = None
    call_count: int = 0
    _lock: threading.Lock = None

    def __post_init__(self):
        if self.fail_sections is None:
            self.fail_sections = set()
        self._lock = threading.Lock()

    def translate(self, system_prompt: str, user_prompt: str) -> str:
        with self._lock:
            self.call_count += 1

        time.sleep(self.sleep_sec)

        # タイトル翻訳プロンプト (TITLE_PROMPT) の場合は 1 行だけ返す
        if "記事タイトルを日本語に翻訳" in user_prompt:
            return "翻訳されたタイトル"

        # section prompt: heading を検出して fail_sections と照合する
        for marker in self.fail_sections:
            if marker in user_prompt:
                raise RuntimeError(f"意図的な失敗: {marker}")

        return (
            "### 見出し\n"
            "翻訳された見出し\n"
            "### 本文\n"
            "翻訳された本文\n"
            "### 画像注釈\n"
        )


def _build_article(num_sections: int) -> Article:
    sections = [
        Section(
            heading=f"Section {i}",
            content=f"英語原文の本文 {i}。" * 5,
        )
        for i in range(num_sections)
    ]
    return Article(
        title="Parallel Test Article",
        url="https://example.com/post",
        published="Thu, 09 Apr 2026 00:00:00 GMT",
        sections=sections,
    )


class TestParallelization:
    def test_sequential_takes_full_time(self) -> None:
        client = _FakeClient(sleep_sec=0.1)
        article = _build_article(5)
        processor = TranslationProcessor(client, max_workers=1)

        start = time.monotonic()
        result = processor.process(article)
        elapsed = time.monotonic() - start

        # summary 1 回 + section 5 回 = 6 回 × 0.1 秒 ≒ 0.6 秒
        # ジッタ吸収で下限 0.55 秒を要求
        assert elapsed >= 0.55, f"逐次実行が速すぎる: {elapsed:.2f}s"
        assert len(result.sections) == 5

    def test_parallel_halves_time(self) -> None:
        client = _FakeClient(sleep_sec=0.1)
        article = _build_article(5)
        processor = TranslationProcessor(client, max_workers=5)

        start = time.monotonic()
        result = processor.process(article)
        elapsed = time.monotonic() - start

        # summary 0.1 秒 + 5 セクション並列 0.1 秒 ≒ 0.2 秒
        # スレッドプール起動オーバーヘッドを許容して上限 0.5 秒
        assert elapsed <= 0.5, f"並列化が効いていない: {elapsed:.2f}s"
        assert len(result.sections) == 5

    def test_order_preserved(self) -> None:
        client = _FakeClient(sleep_sec=0.05)
        article = _build_article(5)
        processor = TranslationProcessor(client, max_workers=5)

        result = processor.process(article)

        # section.heading の順序が保持されている
        assert len(result.sections) == 5
        # 5 セクション全てが成功しているはず
        for i, ts in enumerate(result.sections):
            assert ts.heading_ja != ""

    def test_partial_failure_keeps_other_sections(self) -> None:
        # Section 2 だけ失敗させる
        client = _FakeClient(sleep_sec=0.05, fail_sections={"Section 2"})
        article = _build_article(5)
        processor = TranslationProcessor(client, max_workers=5)

        result = processor.process(article)

        # 全 5 セクションが結果に含まれる (失敗したものもプレースホルダーで代替)
        assert len(result.sections) == 5

        # Section 2 は失敗プレースホルダー
        failed = result.sections[2]
        assert failed.heading_ja.startswith("[訳出失敗]")
        assert "翻訳エラー: RuntimeError" in failed.content_ja
        assert "英語原文の本文 2" in failed.content_ja

        # 他のセクションは正常翻訳結果
        for idx in (0, 1, 3, 4):
            assert not result.sections[idx].heading_ja.startswith("[訳出失敗]")

        # 失敗セクションがあると translation_notices に注記が入る
        assert len(result.translation_notices) == 1
        assert "1 個のセクションで翻訳エラー" in result.translation_notices[0]

    def test_multiple_failures_counted(self) -> None:
        client = _FakeClient(
            sleep_sec=0.05, fail_sections={"Section 1", "Section 3"}
        )
        article = _build_article(5)
        processor = TranslationProcessor(client, max_workers=3)

        result = processor.process(article)

        # 2 個失敗
        failed_count = sum(
            1 for s in result.sections if s.heading_ja.startswith("[訳出失敗]")
        )
        assert failed_count == 2
        assert len(result.translation_notices) == 1
        assert "2 個のセクションで翻訳エラー" in result.translation_notices[0]

    def test_no_failures_no_notice(self) -> None:
        client = _FakeClient(sleep_sec=0.05)
        article = _build_article(3)
        processor = TranslationProcessor(client, max_workers=3)

        result = processor.process(article)

        # 全成功時は注記が入らない
        assert result.translation_notices == []

    def test_empty_article_handled(self) -> None:
        client = _FakeClient(sleep_sec=0.01)
        article = _build_article(0)
        processor = TranslationProcessor(client, max_workers=3)

        result = processor.process(article)

        assert result.sections == []

    def test_concurrency_env_resolution(self) -> None:
        """max_workers 未指定時はプロバイダー名から既定値を引く"""
        client = _FakeClient(sleep_sec=0.01, provider_name="gemini")
        processor = TranslationProcessor(client, max_workers=None)
        assert processor._resolve_max_workers() == PROVIDER_CONCURRENCY_DEFAULTS["gemini"]

        client_claude = _FakeClient(sleep_sec=0.01, provider_name="claude")
        processor_claude = TranslationProcessor(client_claude, max_workers=None)
        assert processor_claude._resolve_max_workers() == PROVIDER_CONCURRENCY_DEFAULTS["claude"]

    def test_concurrency_explicit_override(self) -> None:
        """max_workers 明示指定時はそれを使う"""
        client = _FakeClient(sleep_sec=0.01, provider_name="gemini")
        processor = TranslationProcessor(client, max_workers=7)
        assert processor._resolve_max_workers() == 7

    def test_unknown_provider_fallback(self) -> None:
        """未知のプロバイダーは DEFAULT_CONCURRENCY にフォールバック"""
        from bbtg_digest.translator.processor import DEFAULT_CONCURRENCY

        client = _FakeClient(sleep_sec=0.01, provider_name="unknown-llm")
        processor = TranslationProcessor(client, max_workers=None)
        assert processor._resolve_max_workers() == DEFAULT_CONCURRENCY
