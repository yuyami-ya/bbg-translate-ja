# bytebytego-digest

ByteByteGo（Alex Xu が運営する Substack 上の技術解説パブリケーション）の英語記事を、忠実な日本語訳に変換する CLI ツールである。

要約や独自解説は行わず、**原文の段落構造を維持したまま日本語に翻訳する**。技術用語・サービス名は英語のまま残し、文体は「だ・である」調で整える。

有料記事はブラウザで HTML を保存して食わせることで、ローカルで日本語版を手元に残せる。

## 何ができるのか

- ByteByteGo の記事 URL、保存した HTML ファイル、または stdin の HTML を受け取り、**Google Cloud Translate** (推奨) または Gemini / OpenAI / Claude / claude-code のいずれかで**忠実な日本語翻訳**を生成する
- 記事内の画像（アーキテクチャ図、シーケンス図、スクリーンショット等）は**原画像のまま**バンドルに取り込む（内容には手を加えない）
- 1 記事につき 1 ディレクトリのバンドル（`article.md` + `images/` + `metadata.json`）として出力する。そのまま `cp -r` で Notion / GitHub / 静的サイトに持ち運べる
- 複数セクションを並列翻訳し、GCT 経路なら 5 セクション記事が数秒オーダーで完了する
- 一部のセクションが失敗しても全体を止めず、失敗分は英語原文で代替して出力する

## 翻訳ポリシー

- **要約しない、解説しない**。原文の情報を削ったり、補足の説明を加えたりはしない
- 段落構造は原文と 1 対 1 で対応させる（原文 1 段落 = 日本語 1 段落）
- リスト・引用・コードブロックは原文のまま日本語化する
- 技術用語・サービス名・製品名（`Postgres`, `Kafka`, `Kubernetes`, `gRPC` など）は英語のまま保持
- 人名・企業名も英語のまま
- 文体は「だ・である」調 **(LLM 経路のみ厳守)**

**GCT (`-T google-v2`) 経路の制約**: Google Cloud Translate はプロンプトによる文体指定を受け付けないため、出力は「です・ます」調になる。文体を厳密に「だ・である」調にしたい場合は `-T llm` で LLM 経路を明示する。また、GCT 経路では画像の `alt`/`caption` が空の場合 (Substack 記事はほぼ空) に画像注釈が生成されない。LLM 経路は周辺段落から注釈を推測生成できる。

## 前提

- macOS / Linux
- Python 3.12 以上
- [uv](https://docs.astral.sh/uv/)
- 翻訳バックエンドのいずれか 1 つ:
  - **Google Cloud Translate v2 Basic API キー**（`GOOGLE_TRANSLATE_API_KEY`）— 推奨。最速・最安・最安定。LLM の意訳ドリフトが無い
  - Google Gemini API キー（`GOOGLE_API_KEY`）— LLM 経路。Vision 対応
  - Anthropic Claude API キー（`ANTHROPIC_API_KEY`）— LLM 経路
  - OpenAI API キー（`OPENAI_API_KEY`）— LLM 経路
  - `claude` CLI（[Claude Code](https://docs.claude.com/claude-code)）がインストール済み — API キー不要のフォールバック

## セットアップ

```bash
cd bytebytego-digest
uv sync
cp .env.example .env
# .env を編集して API キーを設定する (1 つ以上)
```

### 推奨: Google Cloud Translate v2 Basic を使う

1. [GCP Console](https://console.cloud.google.com/) でプロジェクトを用意する（既存でも可）
2. 「API とサービス」→「ライブラリ」から **Cloud Translation API** を有効化する
3. 「認証情報」→「認証情報を作成」→「API キー」で API キーを発行する
4. `.env` に設定する:

   ```
   GOOGLE_TRANSLATE_API_KEY=your-gct-api-key
   ```

料金: $20 / 1M chars、毎月 **500k chars 無料**。5 セクション記事 1 本は数 KB 〜 数十 KB オーダーで、実運用では無料枠に十分収まる。

### 代替: LLM 経路を使う

GCT を使わない場合は LLM プロバイダー用の API キーを設定する。

```
GOOGLE_API_KEY=...       # Gemini
# ANTHROPIC_API_KEY=...  # Claude
# OPENAI_API_KEY=...     # OpenAI
```

### バックエンド自動判定の優先順位

`BBTG_TRANSLATOR` を指定しない場合、以下の順で自動判定する。

1. `GOOGLE_TRANSLATE_API_KEY` が設定されていれば **`google-v2`** (GCT 経路)
2. それ以外は `llm` 経路にフォールバックし、さらに以下の順で LLM プロバイダーを選ぶ:
   - `GOOGLE_API_KEY` → `gemini`
   - `ANTHROPIC_API_KEY` → `claude`
   - `OPENAI_API_KEY` → `openai`
   - どれも無ければ `claude` CLI を探して `claude-code`

強制的に LLM 経路を使いたい場合は `BBTG_TRANSLATOR=llm` または `--translator llm` を指定する。

## 使い方

### 基本コマンド

```bash
uv run bbtg-digest translate <INPUT>
```

`<INPUT>` には以下のいずれかを渡す。

| 入力 | 例 |
|------|-----|
| URL | `https://blog.bytebytego.com/p/how-spotify-ships-to-675-million-users` |
| ローカル HTML ファイル | `tmp/my-article.html` |
| `-`（stdin） | `cat article.html \| ...translate -` |

### 無料記事を URL で指定する

```bash
uv run bbtg-digest translate https://blog.bytebytego.com/p/<article-slug>
```

RSS やスクレイピングで本文が取れる無料記事向け。

### 有料記事を HTML 経由で翻訳する（推奨フロー）

ByteByteGo の有料記事は、RSS だと本文が「Read more」で打ち切られる。**有料会員なら**、ブラウザから HTML を保存して食わせることで全文翻訳できる。

1. ブラウザで有料記事を開く（ログイン済みで全文が見える状態）
2. **File → Save Page As → "Webpage, Complete"** で保存する（画像を含む）
3. 保存された HTML ファイルを bbtg-digest に渡す:

   ```bash
   uv run bbtg-digest translate "path/to/(1) Article Title.html"
   ```

   関連する `_files/` フォルダ（画像アセット）も同じ階層にあれば、ローカル相対パスを解決して画像をバンドルに取り込む。

4. 出力は `output/<YYYY-MM-DD>-<slug>/` に作られる。

**注意**: Substack のリーダー経由で保存した HTML は、canonical URL が `substack.com/home/post/p-xxx` 形式になり、元の `blog.bytebytego.com/p/...` URL が取れない。必要なら `--source-url` で上書きできる。未指定時は出力 Markdown の冒頭に注記が自動挿入される。

### stdin 経由

```bash
cat article.html | uv run bbtg-digest translate -
```

パイプから HTML を流し込みたいとき。

### 内容を確認だけしたい（dry-run）

```bash
uv run bbtg-digest translate tmp/article.html --dry-run
```

API を呼ばず、抽出されたタイトル・セクション数・画像数だけを表示する。

## オプション一覧

```
bbtg-digest translate INPUT [OPTIONS]

  --title TEXT             タイトルを上書きする
  --published-at TEXT      公開日を上書きする (ISO 8601 推奨)
  --source-url URL         原文 URL を上書きする
  -T, --translator TEXT    使用する翻訳バックエンド (google-v2 / llm)
  -P, --provider TEXT      LLM 経路時のプロバイダー (gemini / claude / openai / claude-code)
  --model TEXT             使用するモデル (LLM 経路のみ)
  -o, --output-dir DIR     バンドルの出力先ルート (既定: output/)
  --dry-run                API を呼ばずにパース結果を表示する
  --no-images              画像のダウンロード・Mermaid 化をすべて無効化する
  --image-describe         Vision 画像解説を有効化する (現状は未実装、Step 6 予定)
```

## 出力バンドルの構造

1 記事につき 1 ディレクトリが生成される:

```
output/
└── 2026-04-09-how-spotify-ships-to-675-million-users/
    ├── article.md       # 本文 (画像参照は ./images/01-xxx.jpg の相対パス)
    ├── images/
    │   ├── 01-7fba98e1-04eb.jpg
    │   ├── 02-b84eb1d0-84de.png
    │   └── ...
    └── metadata.json    # 原文 URL / 公開日 / プロバイダー / 翻訳日時 等
```

`metadata.json` の例:

```json
{
  "title_ja": "Spotifyがいかにして6億7500万ユーザーに毎週リリースし、障害を起こさないか",
  "source_url": "https://substack.com/home/post/p-193096414",
  "source_url_notice": "原文 URL は Substack リーダー経由のリンクです。元 URL は不明。",
  "published_at": "2026-04-09T04:15:21+09:00",
  "provider": "gemini",
  "model": "gemini-2.5-flash",
  "translated_at": "2026-04-09T04:35:55+09:00",
  "image_count": 7,
  "section_count": 5,
  "failed_sections": 0
}
```

バンドルはディレクトリごと `cp -r` / `rsync` / `git add` で別の場所に運べる。`article.md` 単体ではなく **ディレクトリ全体**を持ち運ぶ必要がある点に注意。

## 環境変数

| 変数 | 既定 | 用途 |
|------|------|------|
| `BBTG_TRANSLATOR` | (未指定 → 自動判定) | 翻訳バックエンド (`google-v2` / `llm`) を明示する |
| `BBTG_PROVIDER` | (未指定 → 自動判定) | LLM 経路時のプロバイダー名を明示する |
| `BBTG_MODEL` | (プロバイダー既定) | LLM 経路時のモデル名を上書きする |
| `BBTG_OUTPUT_DIR` | `./output` | バンドルの出力先ルート |
| `BBTG_FEED_URL` | `https://blog.bytebytego.com/feed` | RSS フィード URL |
| `BBTG_CONCURRENCY` | (バックエンド既定) | セクション並列度。`1` で逐次実行に戻す |
| `GOOGLE_TRANSLATE_API_KEY` | - | Google Cloud Translate v2 Basic 用 API キー (推奨) |
| `GOOGLE_API_KEY` | - | Gemini 用 API キー (LLM 経路) |
| `ANTHROPIC_API_KEY` | - | Claude 用 API キー (LLM 経路) |
| `OPENAI_API_KEY` | - | OpenAI 用 API キー (LLM 経路) |

バックエンド別の既定並列度: **google-v2=8**, gemini=4, claude=2, openai=3, claude-code=1

## 後方互換コマンド

旧 CLI も維持している。

```bash
# RSS から最新 1 記事を翻訳する (既定の挙動、有料記事はスキップされる)
uv run bbtg-digest run --count 1

# 特定 URL を翻訳する
uv run bbtg-digest run --url https://blog.bytebytego.com/p/<slug>

# 全プロバイダーで比較翻訳する
uv run bbtg-digest run --count 1 --compare

# フィードの記事一覧を表示する (API キー不要)
uv run bbtg-digest list --count 10
```

`run` コマンドも内部的に新しいバンドル出力を使う（出力形式は `translate` と同じ）。

## トラブルシューティング

### `GOOGLE_TRANSLATE_API_KEY が設定されていない` エラー

`BBTG_TRANSLATOR=google-v2` を指定したのに API キーが無い場合に出る。`.env` に `GOOGLE_TRANSLATE_API_KEY` を設定するか、`--translator llm` で LLM 経路にフォールバックする。

### `API キーが設定されていません` エラー

LLM 経路で API キーが一切見つからない場合のエラー。`.env` に 1 つ以上の LLM キー (`GOOGLE_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`) を設定するか、`claude` CLI をインストールする。環境変数の反映には新しいシェルを開くか `source .env` を実行する。

### 画像が `> [画像取得失敗: ...]` になる

HTML ファイル経由の場合、`_files/` フォルダが同じディレクトリに無いと画像を解決できない。ブラウザの "Save as Webpage, Complete" で保存し、**HTML とアセットフォルダを一緒に**移動する必要がある。

### 翻訳に時間がかかる

- **GCT 経路 (`google-v2`) に切り替える**のが最も効果的 (LLM 経路の 10 倍以上高速)
- 並列度を上げる: `BBTG_CONCURRENCY=8` (google-v2 なら 8、gemini なら 4、claude なら 2 が既定)
- LLM 経路を続ける場合、Gemini（`gemini-2.5-flash`）は claude / openai より高速かつ安価
- 画像は原画像のまま取り込むだけなので時間は掛からない。`--no-images` は大きな記事でダウンロードを省略したい時のみ有効

### Gemini API が 503 を返す

LLM 経路 (Gemini) 側の一時的な高負荷。この問題を恒常的に回避したい場合は **GCT 経路 (`google-v2`) に切り替える**のが最も確実である。Gemini を使い続ける場合は、既存のリトライ（最大 3 回、10 秒 × 試行回数の待機）で自動復旧することが多い。

### 有料記事のリンクを開いても本文が取れない

Substack のアンロックされた URL でも、セッション Cookie が無いと本文は返らない。有料会員のブラウザで **Save as Webpage, Complete** → HTML ファイル経由で渡すのが確実な方法である。

## 開発

### テスト実行

```bash
uv run pytest -v
```

現状 139 件のユニット/統合テストを持つ。

### 翻訳パイプラインの構成

```
src/bbtg_digest/
├── cli.py                        # click CLI (translate / run / list) + _build_processor
├── config.py                     # 環境変数読込、translator/provider 自動判定
├── content/
│   ├── extractor.py              # BeautifulSoup で h2/h3 セクション分割
│   ├── image_fetcher.py          # 画像バイト列取得 (URL/ローカル両対応)
│   └── models.py                 # Article / Section / Image 等の dataclass
├── feed/
│   ├── fetcher.py                # feedparser で RSS 取得
│   └── parser.py                 # FeedEntry 生成、有料記事判定
├── translator/
│   ├── client.py                 # LLM プロバイダーファクトリ
│   ├── markdown_bridge.py        # Markdown ↔ HTML 往復 (GCT 経路で使用)
│   ├── processor.py              # 翻訳パイプライン (LLM / TranslationProvider 二系統)
│   ├── prompts.py                # SYSTEM / TITLE / SECTION プロンプト (LLM 経路のみ)
│   ├── providers/                # LLM プロバイダー (プロンプト駆動)
│   │   ├── gemini.py             # Google Gemini (Vision 対応)
│   │   ├── claude.py             # Anthropic Claude
│   │   ├── openai_provider.py
│   │   └── claude_code.py        # Claude Code CLI (subprocess)
│   └── translators/              # 純粋翻訳プロバイダー (1 対 1 翻訳)
│       ├── base.py               # TranslationProvider Protocol
│       └── google_v2.py          # Google Cloud Translate v2 Basic
└── output/
    ├── bundler.py                # バンドルディレクトリ生成 (メイン出力)
    ├── markdown.py               # TranslatedArticle → Markdown レンダラ
    └── writer.py                 # legacy の単一 .md 書き出し (後方互換用)
```

### 規約

- コミットメッセージは日本語、Conventional Commits 形式
- ソースコード・ドキュメントに絵文字を使用しない
- 「だ・である」調

### 未着手の改善項目

`TODO.md` を参照する。主な項目は以下。

- **GCT v3 (Advanced) 対応**: Glossary 機能で固有名詞 (`Postgres` / `Kafka` 等) を原文のまま確実に残す。現状の v2 Basic は Glossary 非対応
- **DeepL / opus-mt 等の追加バックエンド**: `TranslationProvider` プロトコルはバックエンド追加を前提に設計してあるので、他の翻訳 API を差し込める
- **Step 6: Vision 画像解説 opt-in**: `--image-describe` フラグの実処理 (現在は CLI オプションとしては受付済みだが未実装)
- **Step 8: テスト・ツール整備**: pytest 設定、conftest、ruff / mypy の整備
- **運用系の細かい改善**: `--skip-existing` / `--retry-failed` / `batch` モード等

## ライセンス / 免責

個人用途での活用を想定している。翻訳対象記事の著作権は各著者・ByteByteGo に帰属する。生成された日本語訳を第三者に公開・再配布する際は、原著作権者の許諾が必要である。
