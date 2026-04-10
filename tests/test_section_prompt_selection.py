"""_translate_section のプロンプト分岐テスト

LLM の出力品質はテストできないが、プロンプトの選択ロジックは確実に検証できる。
"""
from dataclasses import dataclass, field

from bbtg_digest.content.models import Image, Section
from bbtg_digest.translator.processor import TranslationProcessor
from bbtg_digest.translator.prompts import (
    SECTION_PROMPT_NO_IMAGES,
    SECTION_PROMPT_WITH_IMAGES,
)


@dataclass
class _CapturingClient:
    """最後に渡された user_prompt を記録する fake クライアント"""
    last_user_prompt: str = ""
    provider_name: str = "fake"

    def translate(self, system_prompt: str, user_prompt: str) -> str:
        self.last_user_prompt = user_prompt
        return "### 見出し\n翻訳見出し\n### 本文\n翻訳本文\n"


class TestSectionPromptSelection:
    def test_section_with_images_uses_with_images_prompt(self) -> None:
        client = _CapturingClient()
        processor = TranslationProcessor(client)
        section = Section(
            heading="Hello",
            content="Some content.",
            images=[Image(url="https://example.com/a.png", alt="diagram")],
        )

        processor._translate_section("Title", section)

        # 画像ありプロンプトには "### 画像注釈" セクションの指示が含まれる
        assert "### 画像注釈" in client.last_user_prompt
        # 画像情報が埋め込まれている
        assert "画像情報:" in client.last_user_prompt

    def test_section_without_images_uses_no_images_prompt(self) -> None:
        client = _CapturingClient()
        processor = TranslationProcessor(client)
        section = Section(
            heading="Hello",
            content="Some content.",
            images=[],
        )

        processor._translate_section("Title", section)

        # 画像なしプロンプトには "### 画像注釈" セクションが出ない
        # (プロンプト本文のほうに "### 画像注釈" を出力するな と書いてあるのでそこには含まれる)
        # → "`### 画像注釈` は出力してはならない" 系のフレーズが入ることを確認
        assert "### 画像注釈" not in client.last_user_prompt.split("## 出力形式")[1].split("### 見出し")[0] \
            or "出力してはならない" in client.last_user_prompt
        # 画像情報ブロックが含まれない
        assert "画像情報:" not in client.last_user_prompt


class TestPromptContent:
    def test_with_images_prompt_differs_from_no_images(self) -> None:
        assert SECTION_PROMPT_WITH_IMAGES != SECTION_PROMPT_NO_IMAGES

    def test_with_images_has_image_context_placeholder(self) -> None:
        assert "{image_context}" in SECTION_PROMPT_WITH_IMAGES

    def test_no_images_lacks_image_context_placeholder(self) -> None:
        assert "{image_context}" not in SECTION_PROMPT_NO_IMAGES

    def test_both_prompts_require_heading_and_body(self) -> None:
        assert "### 見出し" in SECTION_PROMPT_WITH_IMAGES
        assert "### 本文" in SECTION_PROMPT_WITH_IMAGES
        assert "### 見出し" in SECTION_PROMPT_NO_IMAGES
        assert "### 本文" in SECTION_PROMPT_NO_IMAGES


class TestSectionParsingWithNewPrompts:
    def test_parses_response_without_image_annotation(self) -> None:
        client = _CapturingClient()
        # 画像なしセクションの LLM 出力を模擬
        client.translate = lambda sys, user: (
            "### 見出し\n"
            "日本語見出し\n"
            "### 本文\n"
            "これは翻訳された本文である。複数行にわたる文章。"
        )
        processor = TranslationProcessor(client)
        section = Section(heading="Test", content="English content")

        result = processor._translate_section("Title", section)

        assert result.heading_ja == "日本語見出し"
        assert "これは翻訳された本文である" in result.content_ja
        assert "複数行にわたる文章" in result.content_ja
        assert result.image_annotations == []
