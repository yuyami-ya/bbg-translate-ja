"""翻訳パイプライン

ByteByteGo 記事の英語 HTML を受け取り、忠実な日本語翻訳を行う。要約や解説は
生成せず、原文と 1 対 1 で対応する日本語版を返す。

パイプラインは以下の 2 段階である。
1. タイトルの単発翻訳 (軽量、TITLE_PROMPT 経由の 1 回呼び出し)
2. セクションごとの並列翻訳 (ThreadPoolExecutor、失敗時は英語原文で代替)

画像はバンドラが原画像をそのまま保存する。本パイプラインは画像の加工や
図の再現を行わない (2026-04-09 の設計変更で Mermaid 化を廃止)。
"""
import concurrent.futures
import logging
import re
import time

from bbtg_digest.content.models import (
    Article,
    Section,
    TranslatedArticle,
    TranslatedSection,
)
from bbtg_digest.translator.client import TranslatorClient
from bbtg_digest.translator.markdown_bridge import (
    html_to_markdown,
    markdown_to_html,
)
from bbtg_digest.translator.prompts import (
    SECTION_PROMPT_NO_IMAGES,
    SECTION_PROMPT_WITH_IMAGES,
    SYSTEM_PROMPT,
    TITLE_PROMPT,
)
from bbtg_digest.translator.translators.base import TranslationProvider

logger = logging.getLogger(__name__)

# プロバイダー毎のセクション並列度既定値。レート制限に合わせて低めに設定する。
# "google-v2" は GCT v2 Basic。レート制限が緩く並列化しやすい。
PROVIDER_CONCURRENCY_DEFAULTS: dict[str, int] = {
    "gemini": 4,
    "claude": 2,
    "openai": 3,
    "claude-code": 1,
    "google-v2": 8,
}
DEFAULT_CONCURRENCY = 4


def _clean_title_artifacts(text: str) -> str:
    """タイトル翻訳結果から Markdown 記号や引用符を取り除く

    LLM 経路 (プロンプトで禁じても出してくる) と GCT 経路 (見出し記法の残留)
    の両方で共通して使う。
    """
    text = re.sub(r"^#+\s*", "", text)
    text = text.strip("「」『』\"'")
    return text


def _build_image_context(section: Section) -> str:
    """セクション内の画像情報をプロンプト埋め込み用の文字列に整形する"""
    image_descs: list[str] = []
    for img in section.images:
        desc = f"- alt: {img.alt}" if img.alt else ""
        if img.caption:
            desc += f" caption: {img.caption}"
        if desc:
            image_descs.append(desc)
    if not image_descs:
        return ""
    return "画像情報:\n" + "\n".join(image_descs)


def _build_failed_placeholder(
    section: Section, exc: Exception
) -> TranslatedSection:
    """翻訳失敗したセクションの代替プレースホルダーを作る

    英語原文 + エラーコメントを content_ja に入れる。Markdown 出力時・
    バンドラの failed_sections カウント時に「> 翻訳エラー」で始まる文字列で
    検出できるようにする。
    """
    heading = section.heading or "(イントロ)"
    return TranslatedSection(
        heading_ja=f"[訳出失敗] {heading}",
        content_ja=(
            f"> 翻訳エラー: {type(exc).__name__}: {exc}\n\n"
            f"以下は英語原文である。\n\n{section.content}"
        ),
        images=section.images,
        image_annotations=[],
    )


class TranslationProcessor:
    """記事翻訳パイプライン

    LLM 経路 (``client``) と純粋翻訳経路 (``translator_provider``) の 2 系統を
    排他的に受け取る。片方のみ指定する必要があり、両方指定・両方未指定は
    いずれもエラーになる。

    - LLM 経路: Gemini / Claude / OpenAI / claude-code。プロンプト駆動で
      構造化出力 (``### 見出し / 本文 / 画像注釈``) を要求し、正規表現で
      パースする従来パイプライン。
    - 純粋翻訳経路: Google Cloud Translate 等。プロンプトではなく
      ``translate_text`` で 1 対 1 にテキストを変換する。本文は
      Markdown → HTML → 翻訳 → Markdown で往復する。
    """

    def __init__(
        self,
        client: TranslatorClient | None = None,
        max_workers: int | None = None,
        *,
        translator_provider: TranslationProvider | None = None,
    ) -> None:
        if (client is None) == (translator_provider is None):
            raise ValueError(
                "TranslationProcessor は client か translator_provider の "
                "どちらか一方のみを指定する必要がある"
            )
        self._client = client
        self._translator_provider = translator_provider
        self._max_workers = max_workers

    def process(self, article: Article) -> TranslatedArticle:
        """記事全体を翻訳する

        1. TITLE_PROMPT でタイトルを 1 行だけ訳す (軽量呼び出し)
        2. 各セクションを ThreadPoolExecutor で並列翻訳する
        3. 失敗したセクションは英語原文で代替し、冒頭に注記を付ける
        """
        logger.info("翻訳開始: %s", article.title)

        title_ja = self._translate_title(article.title)

        translated_sections, failure_count = self._translate_sections_parallel(article)

        translation_notices: list[str] = []
        if failure_count > 0:
            translation_notices.append(
                f"注意: {failure_count} 個のセクションで翻訳エラーが発生した。"
                "該当セクションは英語原文で代替してある。"
            )

        logger.info(
            "翻訳完了: %s (失敗セクション %d / %d)",
            article.title,
            failure_count,
            len(article.sections),
        )
        return TranslatedArticle(
            title_ja=title_ja,
            original_url=article.url,
            published=article.published,
            sections=translated_sections,
            translation_notices=translation_notices,
        )

    def _translate_title(self, title: str) -> str:
        """タイトル専用の軽量翻訳呼び出し

        失敗時は原文タイトルをそのまま返す。LLM と GCT 系で経路が分かれる。
        """
        if not title.strip():
            return title

        if self._translator_provider is not None:
            return self._translate_title_with_provider(title)

        try:
            prompt = TITLE_PROMPT.format(title=title)
            result = self._client.translate(SYSTEM_PROMPT, prompt)
            translated = result.strip().splitlines()[0].strip() if result.strip() else ""
            translated = _clean_title_artifacts(translated)
            return translated or title
        except Exception as exc:
            logger.warning("タイトル翻訳に失敗したため原文を使用する: %s", exc)
            return title

    def _translate_title_with_provider(self, title: str) -> str:
        """TranslationProvider を使ったタイトル翻訳"""
        assert self._translator_provider is not None
        try:
            result = self._translator_provider.translate_text(title)
            translated = result.strip().splitlines()[0].strip() if result.strip() else ""
            translated = _clean_title_artifacts(translated)
            return translated or title
        except Exception as exc:
            logger.warning("タイトル翻訳に失敗したため原文を使用する: %s", exc)
            return title

    def _resolve_max_workers(self) -> int:
        """明示指定が無い場合はプロバイダー名から既定値を選ぶ"""
        if self._max_workers is not None:
            return self._max_workers
        if self._translator_provider is not None:
            provider_name = self._translator_provider.name
        else:
            provider_name = getattr(self._client, "provider_name", "")
        return PROVIDER_CONCURRENCY_DEFAULTS.get(provider_name, DEFAULT_CONCURRENCY)

    def _translate_sections_parallel(
        self, article: Article
    ) -> tuple[list[TranslatedSection], int]:
        """セクション翻訳を並列実行する

        - `executor.submit` で各セクションを投入し、インデックス順に結果を取り出す
          (`executor.map` は失敗ハンドリングが難しいため使わない)
        - 例外が出たセクションは「英語原文 + エラーコメント」で代替し、全体は止めない
        - 走り始めた future はキャンセルせず最後まで完走させる (課金は発生する)
        - 順序は入力順を維持する

        Returns:
            (translated_sections, failure_count)
        """
        sections = article.sections
        total = len(sections)
        if total == 0:
            return [], 0

        max_workers = self._resolve_max_workers()
        logger.info(
            "セクション並列翻訳開始: %d セクション, max_workers=%d", total, max_workers
        )

        results: dict[int, TranslatedSection] = {}
        failure_count = 0

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures: list[concurrent.futures.Future] = [
                executor.submit(self._translate_one_section, article, section, i, total)
                for i, section in enumerate(sections)
            ]

            for index, future in enumerate(futures):
                try:
                    results[index] = future.result()
                except Exception as exc:
                    logger.warning(
                        "[sec %d/%d] セクション翻訳失敗、英語原文で代替する: %s",
                        index + 1,
                        total,
                        exc,
                    )
                    results[index] = _build_failed_placeholder(sections[index], exc)
                    failure_count += 1

        return [results[i] for i in range(total)], failure_count

    def _translate_one_section(
        self, article: Article, section: Section, index: int, total: int
    ) -> TranslatedSection:
        """1 セクション分の翻訳を行う (並列スレッドから呼ばれる)

        画像は本メソッドで加工しない。バンドラ側で原画像をそのまま
        `images/` に保存するだけである。
        """
        start = time.monotonic()
        label = section.heading or "(イントロ)"
        logger.info("[sec %d/%d 開始] %s", index + 1, total, label)

        ts = self._translate_section(article.title, section)

        elapsed = time.monotonic() - start
        logger.info("[sec %d/%d 完了] %s (%.1fs)", index + 1, total, label, elapsed)
        return ts

    def _translate_section(self, title: str, section) -> TranslatedSection:
        """個別セクションを翻訳する

        LLM 経路ではプロンプト駆動で構造化出力をパースし、純粋翻訳経路では
        ``translate_text`` を複数回呼ぶ形に分岐する。
        """
        if self._translator_provider is not None:
            return self._translate_section_with_provider(section)

        heading_text = section.heading or "(イントロ)"
        has_images = bool(section.images)

        if has_images:
            image_context = _build_image_context(section)
            prompt = SECTION_PROMPT_WITH_IMAGES.format(
                title=title,
                heading=heading_text,
                content=section.content,
                image_context=image_context,
            )
        else:
            prompt = SECTION_PROMPT_NO_IMAGES.format(
                title=title,
                heading=heading_text,
                content=section.content,
            )

        result = self._client.translate(SYSTEM_PROMPT, prompt)

        # レスポンスから見出しと本文を抽出する
        heading_ja = self._extract_between(result, "### 見出し", "### 本文").strip()

        if has_images:
            content_ja = self._extract_between(result, "### 本文", "### 画像注釈").strip()
            annotations_text = self._extract_after(result, "### 画像注釈").strip()
        else:
            content_ja = self._extract_after(result, "### 本文").strip()
            annotations_text = ""

        # 画像ありでも LLM が「### 画像注釈」を省略した場合のフォールバック
        if not content_ja:
            content_ja = self._extract_after(result, "### 本文").strip()

        # パースに全て失敗した場合 (LLM が形式を守らなかった)、レスポンス全体を本文として扱う
        if not content_ja:
            logger.warning(
                "セクション翻訳のパースに失敗、レスポンス全体をフォールバックとして使用する"
            )
            content_ja = result.strip()

        image_annotations: list[str] = []
        if annotations_text:
            for line in annotations_text.splitlines():
                line = line.strip().lstrip("- ")
                if not line:
                    continue
                # URL や Markdown 画像リンクを注釈から除去する
                line = re.sub(r"!\[.*?\]\(.*?\)", "", line)
                line = re.sub(r"https?://\S+", "", line)
                line = line.strip()
                if line:
                    image_annotations.append(line)

        return TranslatedSection(
            heading_ja=heading_ja or section.heading,
            content_ja=content_ja,
            images=section.images,
            image_annotations=image_annotations,
        )

    def _translate_section_with_provider(
        self, section: Section
    ) -> TranslatedSection:
        """TranslationProvider (GCT 等) を使ってセクションを翻訳する

        - 見出しは ``translate_text`` で単発翻訳する
        - 本文は Markdown → HTML → ``translate_text(format=html)`` → Markdown の
          往復で処理する。``<pre>``/``<code>`` の保護により、コードブロック内
          テキストが誤訳されない
        - 画像注釈は ``caption`` を優先し、無ければ ``alt`` を個別翻訳する。
          LLM 経路と違い「本文中での紹介」文は生成しない (翻訳だけ)
        - どこかで例外が出たら呼び出し側 (``_translate_sections_parallel``) が
          英語原文のプレースホルダーに置き換える
        """
        assert self._translator_provider is not None
        provider = self._translator_provider

        heading_text = section.heading or ""
        if heading_text:
            heading_ja = provider.translate_text(heading_text).strip()
            heading_ja = _clean_title_artifacts(heading_ja) or heading_text
        else:
            heading_ja = ""

        if section.content:
            html_body = markdown_to_html(section.content)
            translated_html = provider.translate_text(html_body, format="html")
            content_ja = html_to_markdown(translated_html).strip()
        else:
            content_ja = ""

        image_annotations: list[str] = []
        for img in section.images:
            source_text = (img.caption or img.alt or "").strip()
            if not source_text:
                continue
            try:
                annotation = provider.translate_text(source_text).strip()
                image_annotations.append(annotation or source_text)
            except Exception as exc:
                logger.warning(
                    "画像注釈の翻訳に失敗、原文で代替する: %s", exc
                )
                image_annotations.append(source_text)

        return TranslatedSection(
            heading_ja=heading_ja or section.heading,
            content_ja=content_ja,
            images=section.images,
            image_annotations=image_annotations,
        )

    @staticmethod
    def _extract_between(text: str, start_marker: str, end_marker: str) -> str:
        """2 つのマーカー間のテキストを抽出する"""
        start_idx = text.find(start_marker)
        if start_idx == -1:
            return ""
        start_idx += len(start_marker)
        end_idx = text.find(end_marker, start_idx)
        if end_idx == -1:
            return text[start_idx:]
        return text[start_idx:end_idx]

    @staticmethod
    def _extract_after(text: str, marker: str) -> str:
        """マーカー以降のテキストを抽出する"""
        idx = text.find(marker)
        if idx == -1:
            return ""
        return text[idx + len(marker):]
