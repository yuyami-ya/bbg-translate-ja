import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import click

from bbtg_digest.config import Config, ConfigError
from bbtg_digest.content.extractor import (
    extract_article,
    extract_html_metadata,
    isolate_article_body,
)
from bbtg_digest.content.models import Article
from bbtg_digest.feed.fetcher import fetch_feed, FeedFetchError
from bbtg_digest.feed.parser import parse_entries
from bbtg_digest.output.bundler import write_bundle
from bbtg_digest.translator.client import TranslatorClient, create_provider
from bbtg_digest.translator.processor import TranslationProcessor
from bbtg_digest.translator.translators import create_translator

# HTML 入力の上限サイズ (ファイル / stdin 共通)。
# 実サンプル tmp/paid-sample-spotify.html が 389 KB なので十分な余裕を確保している。
INPUT_MAX_SIZE_BYTES = 30 * 1024 * 1024

# Substack リーダー経由 HTML であることを示す canonical URL パターン。
SUBSTACK_READER_URL_MARKER = "substack.com/home/post/p-"
SUBSTACK_READER_NOTICE = "原文 URL は Substack リーダー経由のリンクです。元 URL は不明。"


def _effective_backend_name(config: Config) -> str:
    """メタデータに記録するバックエンド名を返す

    GCT 経路 (``config.translator != "llm"``) なら translator 名、
    LLM 経路なら provider 名を優先する。``.env`` に ``BBTG_PROVIDER=gemini``
    が残ったまま GCT 経路を使った場合でも、metadata.json に ``"gemini"`` と
    誤記しないための分岐である。
    """
    if config.translator and config.translator != "llm":
        return config.translator
    return config.provider or config.translator


def _build_processor(config: Config) -> TranslationProcessor:
    """Config から TranslationProcessor を組み立てる

    ``config.translator`` の値によって経路を選ぶ:

    - ``"llm"``: 従来の LLM プロバイダー (Gemini / Claude / OpenAI / claude-code)
      を使い、プロンプト駆動で構造化出力をパースする経路
    - それ以外 (現状は ``"google-v2"``): 純粋翻訳バックエンドを使う経路。
      LLM API キーは不要。
    """
    if config.translator == "llm":
        provider_instance = create_provider(config.provider, config.model or None)
        client = TranslatorClient(provider_instance)
        return TranslationProcessor(client, max_workers=config.concurrency)

    translator_instance = create_translator(config.translator)
    return TranslationProcessor(
        translator_provider=translator_instance,
        max_workers=config.concurrency,
    )


@click.group()
@click.option("--verbose", "-v", is_flag=True, help="詳細ログを出力する")
@click.pass_context
def main(ctx: click.Context, verbose: bool) -> None:
    """ByteByteGo 記事を日本語訳に変換する"""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )
    ctx.ensure_object(dict)
    ctx.obj["verbose"] = verbose


@main.command()
@click.option("--count", "-n", default=1, help="取得記事数")
@click.option("--url", default=None, help="特定記事のURL")
@click.option("--output-dir", "-o", default=None, help="出力ディレクトリ")
@click.option("--model", default=None, help="使用するモデル")
@click.option("--provider", "-P", default=None, help="使用するプロバイダー (gemini / openai / claude)")
@click.option("--compare", is_flag=True, help="全プロバイダーで比較実行する")
@click.option("--dry-run", is_flag=True, help="API を呼ばずにパース結果を表示")
@click.pass_context
def run(
    ctx: click.Context,
    count: int,
    url: str | None,
    output_dir: str | None,
    model: str | None,
    provider: str | None,
    compare: bool,
    dry_run: bool,
) -> None:
    """記事を取得して翻訳する"""
    config = Config.from_env()

    if output_dir:
        config.output_dir = Path(output_dir)
    if model:
        config.model = model
    if provider:
        config.provider = provider

    if url:
        _process_url(config, url, dry_run, compare)
    else:
        _process_feed(config, count, dry_run, compare)


def _process_feed(config: Config, count: int, dry_run: bool, compare: bool = False) -> None:
    """フィードから記事を取得して処理する"""
    try:
        feed = fetch_feed(config.feed_url)
    except FeedFetchError as e:
        click.echo(f"フィード取得エラー: {e}", err=True)
        sys.exit(1)

    entries = parse_entries(feed, count=count)
    if not entries:
        click.echo("処理対象の記事がない", err=True)
        return

    click.echo(f"{len(entries)} 件の記事を処理する", err=True)

    for i, entry in enumerate(entries):
        click.echo(f"\n[{i + 1}/{len(entries)}] {entry.title}", err=True)

        article = extract_article(
            title=entry.title,
            url=entry.url,
            published=entry.published,
            html=entry.content_html,
        )

        if dry_run:
            click.echo(f"  セクション数: {len(article.sections)}", err=True)
            for j, section in enumerate(article.sections):
                click.echo(f"  [{j + 1}] {section.heading or '(イントロ)'} - {len(section.content)} 文字, 画像 {len(section.images)} 枚", err=True)
            continue

        if compare:
            _process_compare(config, article)
        else:
            processor = _build_processor(config)
            translated = processor.process(article)
            bundle_dir = write_bundle(
                translated,
                config.output_dir,
                source_base_dir=article.source_dir,
                provider_name=_effective_backend_name(config),
                model_name=config.model or "",
            )
            click.echo(f"  バンドル保存先: {bundle_dir}", err=True)

    click.echo("\n完了", err=True)


def _process_url(config: Config, url: str, dry_run: bool, compare: bool = False) -> None:
    """特定URLの記事を処理する"""
    # URL が記事ページの場合は、feedparser で直接パース
    import feedparser
    feed = feedparser.parse(url)
    if not feed.entries:
        # URL が記事ページの場合は、HTTP で取得して HTML を直接パース
        import urllib.request
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "bbtg-digest/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                html = resp.read().decode("utf-8")
        except Exception as e:
            click.echo(f"記事取得エラー: {e}", err=True)
            sys.exit(1)

        body_html = isolate_article_body(html)
        metadata = extract_html_metadata(html)

        article = extract_article(
            title=metadata["title"] or "Untitled",
            url=url,
            published=metadata["published_at"] or "",
            html=body_html,
        )
    else:
        entry = feed.entries[0]
        content_html = ""
        if hasattr(entry, "content") and entry.content:
            content_html = entry.content[0].get("value", "")
        elif hasattr(entry, "summary"):
            content_html = entry.summary

        article = extract_article(
            title=entry.get("title", ""),
            url=url,
            published=entry.get("published", ""),
            html=content_html,
        )

    if dry_run:
        click.echo(f"タイトル: {article.title}", err=True)
        click.echo(f"セクション数: {len(article.sections)}", err=True)
        for j, section in enumerate(article.sections):
            click.echo(f"  [{j + 1}] {section.heading or '(イントロ)'} - {len(section.content)} 文字, 画像 {len(section.images)} 枚", err=True)
        return

    if compare:
        _process_compare(config, article)
    else:
        processor = _build_processor(config)
        translated = processor.process(article)
        bundle_dir = write_bundle(
            translated,
            config.output_dir,
            source_base_dir=article.source_dir,
            provider_name=_effective_backend_name(config),
            model_name=config.model or "",
        )
        click.echo(f"バンドル保存先: {bundle_dir}", err=True)


def _process_compare(config: Config, article) -> None:
    """全プロバイダーで比較実行する"""
    providers_to_try = ["gemini", "openai", "claude"]
    for pname in providers_to_try:
        try:
            provider_instance = create_provider(pname, config.model or None)
            client = TranslatorClient(provider_instance)
            processor = TranslationProcessor(client, max_workers=config.concurrency)
            translated = processor.process(article)
            # compare モードではバンドルを上書きしないよう、タイトルにプロバイダー名を含める
            translated.title_ja = f"{translated.title_ja}-{pname}"
            bundle_dir = write_bundle(
                translated,
                config.output_dir,
                source_base_dir=article.source_dir,
                provider_name=pname,
                model_name=config.model or "",
            )
            click.echo(f"  [{pname}] バンドル保存先: {bundle_dir}", err=True)
        except ValueError as e:
            click.echo(f"  [{pname}] スキップ: {e}", err=True)
        except Exception as e:
            click.echo(f"  [{pname}] エラー: {e}", err=True)


@main.command()
@click.argument("input_arg", metavar="INPUT", type=str)
@click.option("--title", default=None, help="タイトルを上書きする")
@click.option("--published-at", "published_at", default=None, help="公開日を上書きする (任意の文字列、ISO 8601 推奨)")
@click.option("--source-url", "source_url", default=None, help="原文 URL を上書きする")
@click.option("--translator", "-T", default=None, help="使用する翻訳バックエンド (google-v2 / llm)")
@click.option("--provider", "-P", default=None, help="LLM バックエンド時のプロバイダー (gemini / openai / claude / claude-code)")
@click.option("--model", default=None, help="使用するモデル (LLM 経路のみ)")
@click.option("--output-dir", "-o", default=None, help="バンドルの出力先ルート (既定: output/)")
@click.option("--dry-run", is_flag=True, help="API を呼ばずにパース結果を表示する")
@click.option("--no-images", is_flag=True, help="画像のダウンロード・Mermaid 化・Vision 解説をすべて無効化する")
@click.option("--image-describe", is_flag=True, help="Vision 対応プロバイダーで画像の日本語解説を生成する (既定無効)")
def translate(
    input_arg: str,
    title: str | None,
    published_at: str | None,
    source_url: str | None,
    translator: str | None,
    provider: str | None,
    model: str | None,
    output_dir: str | None,
    dry_run: bool,
    no_images: bool,
    image_describe: bool,
) -> None:
    """URL / HTML ファイル / stdin から記事を翻訳してバンドルに書き出す

    INPUT は以下のいずれかを受け付ける:

    \b
    - URL (http:// または https:// で始まる)
    - ローカル HTML ファイルのパス
    - "-" (stdin から HTML を読む)
    """
    config = Config.from_env()
    if output_dir:
        config.output_dir = Path(output_dir)
    if model:
        config.model = model
    if provider:
        config.provider = provider
    if translator:
        config.translator = translator
        # 元が google-v2 自動検出で provider が未解決だった場合、llm に
        # 差し替えた時点で LLM プロバイダーを遅延解決する必要がある。
        if config.translator == "llm" and not config.provider:
            config.provider = Config.resolved_provider()

    kind, payload = _resolve_input(input_arg)
    html, base_dir, file_mtime, fallback_source_url = _load_translate_input(kind, payload)

    article = _build_article_from_html(
        html=html,
        base_dir=base_dir,
        cli_title=title,
        cli_published_at=published_at,
        cli_source_url=source_url,
        file_mtime=file_mtime,
        fallback_source_url=fallback_source_url,
    )

    if no_images:
        for section in article.sections:
            section.images = []

    if dry_run:
        click.echo(f"タイトル: {article.title}", err=True)
        click.echo(f"公開日: {article.published or '(不明)'}", err=True)
        click.echo(f"原文 URL: {article.url or '(不明)'}", err=True)
        click.echo(f"セクション数: {len(article.sections)}", err=True)
        for j, section in enumerate(article.sections):
            click.echo(
                f"  [{j + 1}] {section.heading or '(イントロ)'} - "
                f"{len(section.content)} 文字, 画像 {len(section.images)} 枚",
                err=True,
            )
        return

    processor = _build_processor(config)
    translated = processor.process(article)

    # Substack リーダー経由 HTML の注記を付与
    if SUBSTACK_READER_URL_MARKER in (article.url or ""):
        translated.source_url_notice = SUBSTACK_READER_NOTICE

    # image_describe は Step 6 で実装する予定。現状はログに記録のみ。
    if image_describe:
        logging.getLogger(__name__).info(
            "--image-describe は指定されたが Step 6 未実装のため無効化する"
        )

    bundle_dir = write_bundle(
        translated,
        config.output_dir,
        source_base_dir=article.source_dir,
        provider_name=_effective_backend_name(config),
        model_name=config.model or "",
    )
    click.echo(f"バンドル保存先: {bundle_dir}", err=True)


def _resolve_input(input_arg: str) -> tuple[str, object]:
    """入力文字列から (kind, payload) を返す

    kind は "stdin" / "url" / "file" のいずれか。payload は:
    - stdin: 読み取った HTML 文字列
    - url: 入力文字列そのもの
    - file: Path オブジェクト (resolve 済み)

    Raises:
        click.UsageError: URL でもファイルでもない場合。
    """
    if input_arg == "-":
        return "stdin", _read_stdin_with_limit()
    if input_arg.startswith(("http://", "https://")):
        return "url", input_arg
    path = Path(input_arg)
    if path.is_file():
        return "file", path.resolve()
    raise click.UsageError(
        f"URL でもファイルでもない: {input_arg} "
        "(http(s):// で始まる URL、既存のファイルパス、または - を指定する)"
    )


def _read_stdin_with_limit() -> str:
    """stdin から HTML を読み取り、30 MB を超えた時点で打ち切る"""
    raw = sys.stdin.buffer.read(INPUT_MAX_SIZE_BYTES + 1)
    if len(raw) > INPUT_MAX_SIZE_BYTES:
        raise click.UsageError(
            f"stdin が上限 {INPUT_MAX_SIZE_BYTES} バイトを超えた"
        )
    return raw.decode("utf-8", errors="replace")


def _load_translate_input(
    kind: str, payload: object
) -> tuple[str, Path | None, datetime | None, str | None]:
    """kind / payload から HTML 本体と補足情報を取り出す

    Returns:
        (html, base_dir, file_mtime, fallback_source_url)
    """
    if kind == "stdin":
        assert isinstance(payload, str)
        return payload, None, None, None

    if kind == "file":
        assert isinstance(payload, Path)
        size = payload.stat().st_size
        if size > INPUT_MAX_SIZE_BYTES:
            raise click.UsageError(
                f"ファイルサイズが上限 {INPUT_MAX_SIZE_BYTES} バイトを超えた: {payload} ({size} bytes)"
            )
        html = payload.read_text(encoding="utf-8", errors="replace")
        base_dir = payload.parent
        mtime = datetime.fromtimestamp(payload.stat().st_mtime, tz=timezone.utc).astimezone()
        fallback = f"local-file:{payload}"
        return html, base_dir, mtime, fallback

    if kind == "url":
        assert isinstance(payload, str)
        html = _fetch_url_html(payload)
        return html, None, None, payload

    raise click.UsageError(f"未対応の入力種別: {kind}")


def _fetch_url_html(url: str) -> str:
    """URL から HTML を取得する"""
    import urllib.request

    try:
        request = urllib.request.Request(url, headers={"User-Agent": "bbtg-digest/1.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read(INPUT_MAX_SIZE_BYTES + 1)
    except Exception as exc:
        raise click.UsageError(f"URL の取得に失敗した: {url}: {exc}") from exc

    if len(raw) > INPUT_MAX_SIZE_BYTES:
        raise click.UsageError(
            f"URL 応答のサイズが上限 {INPUT_MAX_SIZE_BYTES} バイトを超えた: {url}"
        )
    return raw.decode("utf-8", errors="replace")


def _build_article_from_html(
    html: str,
    base_dir: Path | None,
    cli_title: str | None,
    cli_published_at: str | None,
    cli_source_url: str | None,
    file_mtime: datetime | None,
    fallback_source_url: str | None,
) -> Article:
    """HTML から Article を構築する (paywall 判定は行わない)"""
    body_html = isolate_article_body(html)
    metadata = extract_html_metadata(html)

    title = cli_title or metadata["title"] or "Untitled"

    if cli_published_at:
        published = cli_published_at
    elif metadata["published_at"]:
        published = metadata["published_at"]
    elif file_mtime is not None:
        published = file_mtime.isoformat()
    else:
        published = ""

    if cli_source_url:
        source_url = cli_source_url
    elif metadata["source_url"]:
        source_url = metadata["source_url"]
    elif fallback_source_url:
        source_url = fallback_source_url
    else:
        source_url = ""

    article = extract_article(
        title=title,
        url=source_url,
        published=published,
        html=body_html,
    )
    article.source_dir = base_dir
    return article


@main.command(name="list")
@click.option("--count", "-n", default=10, help="表示件数")
def list_articles(count: int) -> None:
    """フィードの記事一覧を表示する"""
    try:
        config = Config.from_env()
    except (ValueError, ConfigError):
        # list コマンドは API キー不要だが Config.from_env() がエラーになるため
        # フォールバック
        feed_url = "https://blog.bytebytego.com/feed"
        feed = fetch_feed(feed_url)
        entries = parse_entries(feed, count=count)
        for i, entry in enumerate(entries):
            click.echo(f"[{i + 1}] {entry.title}")
            click.echo(f"    {entry.url}")
            click.echo(f"    {entry.published}")
            click.echo()
        return

    feed = fetch_feed(config.feed_url)
    entries = parse_entries(feed, count=count)

    for i, entry in enumerate(entries):
        click.echo(f"[{i + 1}] {entry.title}")
        click.echo(f"    {entry.url}")
        click.echo(f"    {entry.published}")
        click.echo()
