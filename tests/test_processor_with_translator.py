"""TranslationProvider 経路の TranslationProcessor 動作テスト

純粋翻訳バックエンド (Google Cloud Translate 等) を差し込んだ場合の
挙動を検証する。実 HTTP は叩かず、duck-typed なフェイク
TranslationProvider を注入する。
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field

import pytest

from bbtg_digest.content.models import Article, Image, Section
from bbtg_digest.translator.processor import (
    PROVIDER_CONCURRENCY_DEFAULTS,
    TranslationProcessor,
)
from bbtg_digest.translator.translators.base import TranslationError


@dataclass
class _FakeTranslator:
    """TranslationProvider Protocol を満たす duck-typed フェイク

    ``translations`` に登録された固定マッピングを優先し、無ければ
    入力に ``[ja]`` を前置して返す。``format="html"`` の場合は
    ``<p>...</p>`` の中身だけを訳す正規表現ベースの簡易実装で、
    ``<pre>``/``<code>`` は触らない (GCT の挙動を粗く模倣している)。
    """
    name: str = "fake-translator"
    translations: dict[str, str] = field(default_factory=dict)
    fail_on: set[str] = field(default_factory=set)
    calls: list[tuple[str, str]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def translate_text(
        self,
        text: str,
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: str = "text",
    ) -> str:
        with self._lock:
            self.calls.append((text, format))
        if text in self.fail_on:
            raise TranslationError(f"fake fail: {text[:30]}")
        if text in self.translations:
            return self.translations[text]
        if format == "html":
            def _translate_p(match: re.Match[str]) -> str:
                return "<p>[ja]" + match.group(1) + "</p>"

            return re.sub(
                r"<p>(.*?)</p>", _translate_p, text, flags=re.DOTALL
            )
        return f"[ja]{text}"

    def translate_batch(
        self,
        texts: list[str],
        *,
        source_lang: str = "en",
        target_lang: str = "ja",
        format: str = "text",
    ) -> list[str]:
        return [
            self.translate_text(
                t,
                source_lang=source_lang,
                target_lang=target_lang,
                format=format,
            )
            for t in texts
        ]


def _make_article(sections: list[Section], title: str = "Sample Title") -> Article:
    return Article(
        title=title,
        url="https://example.com/post",
        published="2026-04-11",
        sections=sections,
    )


# === constructor ===


def test_init_requires_exactly_one_backend():
    """client と translator_provider は排他かつ必須"""
    with pytest.raises(ValueError):
        TranslationProcessor()
    with pytest.raises(ValueError):
        TranslationProcessor(
            client=object(),  # type: ignore[arg-type]
            translator_provider=_FakeTranslator(),
        )


# === title translation ===


def test_title_translated_via_translator():
    translator = _FakeTranslator(
        translations={"Sample Title": "サンプルタイトル"}
    )
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [Section(heading="Intro", content="Body paragraph.")]
    )
    result = processor.process(article)

    assert result.title_ja == "サンプルタイトル"


def test_title_cleanup_strips_markdown_and_quotes():
    translator = _FakeTranslator(
        translations={"Sample Title": '# "日本語タイトル"'}
    )
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article([Section(heading="", content="body")])
    result = processor.process(article)

    assert result.title_ja == "日本語タイトル"


def test_title_failure_falls_back_to_original():
    translator = _FakeTranslator(fail_on={"Sample Title"})
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article([Section(heading="Intro", content="body")])
    result = processor.process(article)

    assert result.title_ja == "Sample Title"


# === section translation (without images) ===


def test_section_without_images_roundtrip():
    translator = _FakeTranslator()
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [
            Section(
                heading="Intro",
                content="This is a paragraph.",
                images=[],
            )
        ]
    )
    result = processor.process(article)

    assert len(result.sections) == 1
    ts = result.sections[0]
    assert ts.heading_ja == "[ja]Intro"
    assert "[ja]This is a paragraph." in ts.content_ja
    assert ts.image_annotations == []


def test_section_body_sent_with_html_format():
    """本文翻訳リクエストが format=html で送られること"""
    translator = _FakeTranslator()
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [Section(heading="H", content="Body.", images=[])]
    )
    processor.process(article)

    html_calls = [c for c in translator.calls if c[1] == "html"]
    assert len(html_calls) >= 1
    assert any("<p>Body.</p>" in c[0] for c in html_calls)


def test_code_block_preserved_through_translation():
    """コードブロック内テキストは <pre> 経由で翻訳対象外になる"""
    translator = _FakeTranslator()
    processor = TranslationProcessor(translator_provider=translator)

    md_content = (
        "Here is code:\n\n"
        "```python\n"
        "def greet():\n"
        "    print('hello')\n"
        "```\n"
    )
    article = _make_article(
        [Section(heading="Code Demo", content=md_content, images=[])]
    )
    result = processor.process(article)

    ts = result.sections[0]
    assert "[ja]Here is code:" in ts.content_ja
    assert "def greet():" in ts.content_ja
    assert "print('hello')" in ts.content_ja
    # コード本文には [ja] が付かないこと
    assert "[ja]def greet()" not in ts.content_ja


def test_empty_section_content_is_empty_string():
    translator = _FakeTranslator()
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article([Section(heading="Empty", content="", images=[])])
    result = processor.process(article)

    ts = result.sections[0]
    assert ts.heading_ja == "[ja]Empty"
    assert ts.content_ja == ""


# === section translation (with images) ===


def test_section_with_images_uses_caption_and_alt_for_annotations():
    translator = _FakeTranslator(
        translations={
            "a cat": "ネコ",
            "an architecture diagram": "アーキテクチャ図",
        }
    )
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [
            Section(
                heading="Visuals",
                content="See images below.",
                images=[
                    Image(url="x1.png", alt="a cat", caption=""),
                    Image(url="x2.png", alt="", caption="an architecture diagram"),
                    Image(url="x3.png", alt="", caption=""),  # 空はスキップ
                ],
            )
        ]
    )
    result = processor.process(article)

    ts = result.sections[0]
    assert ts.image_annotations == ["ネコ", "アーキテクチャ図"]


def test_caption_preferred_over_alt():
    """caption が優先され、alt はフォールバック"""
    translator = _FakeTranslator(
        translations={"caption wins": "キャプション優先"}
    )
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [
            Section(
                heading="H",
                content="body",
                images=[Image(url="x.png", alt="alt text", caption="caption wins")],
            )
        ]
    )
    result = processor.process(article)

    assert result.sections[0].image_annotations == ["キャプション優先"]


def test_image_annotation_failure_uses_source_text():
    translator = _FakeTranslator(fail_on={"caption text"})
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [
            Section(
                heading="H",
                content="body",
                images=[Image(url="x.png", alt="", caption="caption text")],
            )
        ]
    )
    result = processor.process(article)

    ts = result.sections[0]
    assert ts.image_annotations == ["caption text"]


# === failure handling ===


def test_section_failure_falls_back_to_english_placeholder():
    """translator_provider の例外は英語原文プレースホルダーに変換される"""
    translator = _FakeTranslator(fail_on={"Bad Heading"})
    processor = TranslationProcessor(translator_provider=translator)

    article = _make_article(
        [
            Section(heading="Good Heading", content="Good body.", images=[]),
            Section(heading="Bad Heading", content="Bad body.", images=[]),
        ]
    )
    result = processor.process(article)

    assert len(result.sections) == 2
    assert result.sections[0].heading_ja == "[ja]Good Heading"

    bad = result.sections[1]
    assert bad.heading_ja.startswith("[訳出失敗]")
    assert "Bad body." in bad.content_ja
    assert result.translation_notices
    assert "1 個のセクションで翻訳エラー" in result.translation_notices[0]


# === concurrency resolution ===


def test_google_v2_concurrency_default_is_registered():
    assert PROVIDER_CONCURRENCY_DEFAULTS.get("google-v2") == 8


def test_concurrency_resolved_from_translator_name():
    translator = _FakeTranslator(name="google-v2")
    processor = TranslationProcessor(translator_provider=translator)

    assert processor._resolve_max_workers() == 8


def test_explicit_max_workers_overrides_default():
    translator = _FakeTranslator(name="google-v2")
    processor = TranslationProcessor(
        translator_provider=translator, max_workers=3
    )

    assert processor._resolve_max_workers() == 3


def test_unknown_translator_name_falls_back_to_default():
    translator = _FakeTranslator(name="unknown-backend")
    processor = TranslationProcessor(translator_provider=translator)

    # DEFAULT_CONCURRENCY = 4
    assert processor._resolve_max_workers() == 4
