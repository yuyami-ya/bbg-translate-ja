# bytebytego-digest

ByteByteGo（Alex Xu が運営する Substack 上の技術解説パブリケーション）の英語記事を、**忠実な日本語訳** + Mermaid 図に変換する CLI ツール。要約や独自解説は行わず、原文の段落構造を維持したまま翻訳する。有料記事は HTML を保存して食わせる運用。

**詳しい使い方は [README.md](./README.md) を参照する。**

## ユーザー向けの案内

ユーザーが「このツールをどう使うか」「ByteByteGo の記事を翻訳したい」「有料記事を翻訳したい」などと聞いてきた場合は、README.md の内容をもとに以下を案内する。

### 最短の使い方

```bash
# 無料記事を URL で翻訳
uv run bbtg-digest translate https://blog.bytebytego.com/p/<article-slug>

# 有料記事をローカル HTML 経由で翻訳 (有料会員のブラウザで "Save Page As > Webpage, Complete" した HTML)
uv run bbtg-digest translate "path/to/article.html"

# 内容確認のみ (API 呼び出しなし)
uv run bbtg-digest translate <input> --dry-run
```

### ユーザーがよく聞くこと

| 質問 | 案内 |
|------|------|
| ByteByteGo って何？ | Alex Xu（"System Design Interview" 著者）の Substack パブリケーション。システム設計・アーキテクチャ・DB 内部構造などの技術解説記事。無料も有料も同じ Substack 上。 |
| 有料記事をどう翻訳する？ | ブラウザで有料会員ログイン状態で記事を開き、**File → Save Page As → "Webpage, Complete"** で HTML + `_files/` フォルダを保存。HTML ファイルを `bbtg-digest translate <file>` に渡す。`_files/` は HTML と同じ階層にある必要がある。 |
| 翻訳が遅い | `BBTG_CONCURRENCY=4` で並列度を上げるか、`--no-images` で Mermaid 生成を無効化する。Gemini（`gemini-2.5-flash`）が現状最速。 |
| API キーが無い環境 | GCT を使わないなら `claude` CLI（Claude Code）がインストール済みなら `claude-code` プロバイダーに自動フォールバックする。`.env` に何も設定していなくても動く。推奨は `GOOGLE_TRANSLATE_API_KEY` を設定して GCT 経路を使う方法。 |
| 出力はどこ？ | `output/<YYYY-MM-DD>-<slug>/` ディレクトリに `article.md` + `images/` + `metadata.json` のバンドル形式。ディレクトリごとコピーすれば別環境に持ち運べる。 |
| 画像が `> [画像取得失敗: ...]` になる | HTML ファイル経由の場合、`_files/` フォルダが無いと画像を解決できない。Save as Webpage, Complete で HTML とアセットフォルダを一緒に保存する必要がある。 |

### 画像が Mermaid 化されない場合

MERMAID_PROMPT は「再現不可能な図（写真・スクリーンショット等）は `SKIP` を返せ」と指示している。つまり「システム設計図ではない画像」は意図的に Mermaid 化されない。該当画像はバンドルに原画像として保存されるだけで、Markdown にはそのまま埋め込まれる。

## 技術スタック
- Python 3.12+ / uv
- Google Cloud Translate v2 Basic (推奨翻訳バックエンド、素の HTTP を `requests` で叩く)
- google-genai / anthropic / openai SDK (LLM 経路用)
- feedparser / BeautifulSoup / click
- markdown / markdownify (GCT 経路の Markdown ↔ HTML 往復)

## よく使うコマンド

| 用途 | コマンド |
|------|---------|
| 依存インストール | `uv sync` |
| 記事翻訳 (新) | `uv run bbtg-digest translate <INPUT>` |
| 記事翻訳 (旧、後方互換) | `uv run bbtg-digest run --count 1` |
| フィード一覧表示 (API キー不要) | `uv run bbtg-digest list --count 10` |
| テスト実行 | `uv run pytest -v` |

## アーキテクチャ要点

- **翻訳パイプライン**: `src/bbtg_digest/translator/processor.py` の `TranslationProcessor.process()` が title → セクション並列翻訳 の構成。`client` (LLM 経路) と `translator_provider` (GCT 経路) の二系統を排他的に受け取り、片方を注入するだけで挙動を切り替える。セクションは `ThreadPoolExecutor` で並列実行し、失敗時は英語原文で代替する（部分続行）。
- **GCT 経路**: 本文は `markdown_bridge.markdown_to_html` → `GoogleTranslateV2Provider.translate_text(format="html")` → `html_to_markdown` の往復。`<pre>`/`<code>` はコード本文を翻訳対象外にする GCT の仕様で保護される。画像注釈は `caption` または `alt` を個別翻訳する。
- **LLM 経路**: 従来どおり `SECTION_PROMPT_*` でプロンプト駆動の構造化出力 (`### 見出し / 本文 / 画像注釈`) を要求し、正規表現でパースする。Gemini は Vision 対応なので画像解説 (Step 6) に使える。
- **本文抽出**: `src/bbtg_digest/content/extractor.py::isolate_article_body` が `div.body → article → div.available-content → div.post-content → 全体` の順で本文コンテナを探索する。Substack の実サンプル（`tmp/paid-sample-spotify.html`）を前提に設計されている。
- **画像取得**: `src/bbtg_digest/content/image_fetcher.py::fetch_image_bytes` がリモート URL とローカル相対パスの両方に対応。Gemini Vision は `Part.from_bytes()` 経由で画像バイトを渡す（以前の `Part.from_uri` は一般 URL 非対応でバグだった）。
- **バンドル出力**: `src/bbtg_digest/output/bundler.py::write_bundle` が 1 記事 1 ディレクトリを生成する。画像取得失敗は `> [画像取得失敗: ...]` 注記で代替し、全体 fail しない。
- **バックエンド自動判定 (2 段階)**:
  1. `Config.resolved_translator()` で `GOOGLE_TRANSLATE_API_KEY` があれば `"google-v2"`、無ければ `"llm"`
  2. `"llm"` の時だけ `Config.resolved_provider()` で `GOOGLE_API_KEY` → gemini → `ANTHROPIC_API_KEY` → claude → `OPENAI_API_KEY` → openai → `claude` CLI → claude-code の順に選ぶ
  3. `BBTG_TRANSLATOR` と `BBTG_PROVIDER` の明示指定があればそれらが優先される
- **CLI 組み立て**: `cli._build_processor(config)` が `config.translator` から経路を選んで `TranslationProcessor` を作る。`_process_feed` / `_process_url` / `translate` の 3 箇所で共通利用している。

## 規約
- コミットメッセージは日本語、Conventional Commits 形式
- 「だ・である」調
- ソースコードに絵文字を使用しない

## 改善履歴と今後の TODO

- 計画ファイル:
  - `.omc/plans/bytebytego-digest-ux-paid-articles.md` (rev 3) — UX / 有料記事対応
  - `.omc/plans/bytebytego-digest-google-translate.md` — GCT v2 統合
- 実装済み:
  - Step 0-5 (Gemini バグ修正 / プロバイダー自動判定 / extractor リファクタ / 出力バンドル新設 / translate コマンド新設 / 並列化 / プロンプト強化)
  - 翻訳モード化リファクタ (要約・解説をやめて忠実翻訳に切替)
  - **GCT v2 統合** (2026-04-11): `TranslationProvider` プロトコル新設、`GoogleTranslateV2Provider` 実装、`markdown_bridge` 追加、`TranslationProcessor` 二系統化、`--translator` CLI オプション、自動判定の 2 段階化
- 未着手 TODO: **[TODO.md](./TODO.md)** を参照する。次の優先候補は GCT v3 (Glossary 対応) への拡張、Step 6 (Vision 画像解説 opt-in)、Step 8 (テスト整備)、運用系の細かい改善。
