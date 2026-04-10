# bytebytego-digest: UX 改善・有料記事対応・翻訳高速化 計画 (rev 3)

## 1. サマリ

bytebytego-digest を「日常的に使える道具」に引き上げるための計画である。主眼は 5 点ある。第一に、Gemini Vision 既存実装の `Part.from_uri` 誤用を修正する (Step 0、既存バグ)。第二に、CLI の引数設計を整理し、新サブコマンド `translate <INPUT>` で URL / HTML ファイル / stdin を**必須の位置引数 1 つ**で受ける (引数レスモードは削除、ユーザーは常に input を明示する)。第三に、Substack の「Save as Webpage, Complete」で保存した HTML を直接食わせ有料記事を運用カバーする。第四に、翻訳成果物を**ディレクトリバンドル** (`output/<date>-<slug>/` に `article.md` + `images/` + `metadata.json`) として書き出し、そのまま公開先 (GitHub / GCS / Notion 等) に運べる形にする。第五に、セクション翻訳を `ThreadPoolExecutor` で並列化し、失敗セクションは英語原文で代替しつつ全体を止めない。画像の日本語化は Mermaid プロンプト強化を主、Vision 解説 (opt-in) を補とする。

## 2. 要求の分解

### Must
- **M1. 簡単に使えるようにする**: 新サブコマンド `translate <INPUT>` が唯一の入口となる。`INPUT` は必須の位置引数で、URL / ローカル HTML ファイル / `-` (stdin) のいずれかを明示指定する。引数レスで最新記事を自動取得するモードは持たない (覚えるべきモードを減らし、挙動を予測可能にする)。
- **M2. 有料記事を処理できるようにする**: ブラウザから保存した HTML ファイルまたは stdin から全文を受け付け、paywall 判定をスキップして翻訳する。
- **M3. 公開可能な出力バンドル**: 1 記事につき 1 ディレクトリ (`output/<YYYY-MM-DD>-<slug>/`) を生成し、その中に `article.md` (画像参照は相対パス)、`images/` (記事内で使われる画像をローカル保存)、`metadata.json` (原文 URL / 公開日 / タイトル / provider / 翻訳日時 / 注記) を配置する。ディレクトリごと zip / `rsync` / `git add` で公開先に運べる形にする。最終的な公開先 (GitHub / GCS / Notion 等) は未定のため、当面はローカル保存のみ。アップロード機能は Out of scope。

### Want
- **W1. 画像の日本語化**: Mermaid プロンプトを強化し日本語ラベル比率を上げる。Vision 対応プロバイダーで画像解説を付けるオプションを `--image-describe` として opt-in で提供する。

### Out of scope
- **O1.** 画像再生成 (Gemini Image generation / DALL-E 等)
- **O2.** Google 翻訳 API (deepl / google-cloud-translate) 導入
- **O3.** RSS 以外の情報源追加 (Medium / Twitter 等)
- **O4.** Web UI 化
- **O5.** Cookie / 認証による有料記事の自動取得
- **O6.** Markdown 以外の出力フォーマット (HTML / PDF / EPUB)
- **O7.** LLM 出力のスナップショットテスト (非決定性のため)
- **O8.** 非同期 (asyncio) 化 (ThreadPoolExecutor で十分)
- **O9.** 公開先への自動アップロード (GitHub / GCS / Notion 等)。バンドル生成までで止め、ユーザーが手動で運ぶ。
- **O10.** 引数レスでの最新記事取得。rev 2 まで検討したが、M1 の「挙動を予測可能に」を優先して削除。必要なら `bbtg-digest run --count 1` (既存の後方互換コマンド) が代替手段となる。

## 3. 現状把握の要約

### 3.1 コード構成

```
src/bbtg_digest/
├── cli.py              # click group: run / list
├── config.py           # .env 読込、BBTG_* 環境変数
├── feed/{fetcher,parser}.py
├── content/{extractor,models}.py
├── translator/
│   ├── client.py       # create_provider factory、TranslatorClient wrapper
│   ├── processor.py    # 同期パイプライン (summary → sections → conclusion)
│   ├── prompts.py
│   └── providers/{base,gemini,openai_provider,claude,claude_code}.py
└── output/{markdown,writer}.py
```

### 3.2 CLI の現状 (実コード)

`src/bbtg_digest/cli.py:16-38` が click group 定義。`run` サブコマンドに `--count / --url / --output-dir / --model / --provider / --compare / --dry-run` の 7 オプションがある。引数レスの `bbtg-digest run` (L62) で RSS 最新 1 本を取得する。`list` サブコマンドは `--count` のみ (L204-L205)。

### 3.3 翻訳パイプラインの現状 (実コード)

`src/bbtg_digest/translator/processor.py:23-62` の `process` メソッドは**同期実装** (`async` ではない)。Stage 1 で `_generate_summary` を呼び、Stage 2 で `for i, section in enumerate(article.sections)` (L32) の**逐次ループ**でセクション翻訳を行う。Vision 対応プロバイダーのみセクション内の画像を Mermaid 化する (L42-L47)。Stage 3 の `_build_conclusion` は API 呼び出しをしない (L52)。

各プロバイダーの `generate` も同期。Gemini のリトライは `time.sleep` (`providers/gemini.py:42`)。セクション数 5-8 個 × 往復 2-4 秒で体感 20-30 秒 (**見積もり**、実測ではない) という状況。

### 3.4 Config の現状 (実コード)

`src/bbtg_digest/config.py:7-32` は dataclass。`Config.from_env` (L16-L32) で `.env` を手動パースし、`os.environ.get("BBTG_PROVIDER", "gemini")` で provider を読む (L28)。`"gemini"` がハードコードされており、環境変数未指定時は必ず gemini になる。API キー不在時は `create_provider` (`translator/client.py:28-44`) で `ValueError("GOOGLE_API_KEY が設定されていない")` 等が raise される。

### 3.5 有料記事判定の現状 (実コード)

`src/bbtg_digest/feed/parser.py:52-61` の `_is_paid_article` は `"paywall-title" in html` or 末尾 `Read more</a>` パターンで判定する。RSS 経由の `parse_entries` でのみ呼ばれ (L32-L35)、有料記事は**ログに出してスキップ**される。`_process_url` (`cli.py:111-177`) では判定は**走らない**。HTML ファイル / stdin の入り口は**無い**。

### 3.6 プロバイダー能力マトリクス

| プロバイダー | API キー | 既定モデル | Vision |
|---|---|---|---|
| gemini | `GOOGLE_API_KEY` | gemini-2.5-flash | 対応 (`generate_with_image`) ※Critical #7 のバグあり |
| openai | `OPENAI_API_KEY` | gpt-4o | 非対応 |
| claude | `ANTHROPIC_API_KEY` | claude-sonnet-4-20250514 | 非対応 |
| claude-code | 不要 (ローカル `claude` CLI を subprocess 呼び出し、`DISABLE_OMC=1` `OMC_SKIP_HOOKS=all` 付き) | claude-sonnet-4-20250514 | 非対応 |

### 3.7 Gemini `Part.from_uri` 既存バグ (Critical #7)

`src/bbtg_digest/translator/providers/gemini.py:46-69` の `generate_with_image` は以下を実装している。

```python
response = self._client.models.generate_content(
    model=self._model,
    contents=[
        Part.from_uri(file_uri=image_url, mime_type="image/png"),  # L56
        prompt,
    ],
)
```

`google-genai` SDK の `Part.from_uri` は `gs://` または Google Files API URI (`files/...`) のみを受け付け、`https://substackcdn.com/...` のような一般 Web URL は受け付けない。そのため既存の Mermaid 生成は、RSS 経由の記事であっても**実際には動作していない可能性が高い**。これは既存バグとして Step 0 で修正する。

また `mime_type="image/png"` の決め打ちも、実際には jpg / webp の画像が混ざる Substack 記事では不正確である。`mimetypes.guess_type()` で URL / ファイル拡張子から推測すべきである。

### 3.8 Substack 有料記事 HTML 実サンプルの解析結果

ユーザー提供の `tmp/paid-sample-spotify.html` (389 KB / 608 行、`How Spotify Ships to 675 Million Users Every Week Without Breaking Things` の有料記事を Substack リーダーから「Save as Webpage, Complete」で保存したもの) の確定事項。以下は **`tmp/paid-sample-spotify.html` の実解析結果のみ**に基づき、ネット上の一般論は含めない。

**DOM 構造の確定事項**:
- 外側のコンテナは `<article class="pencraft ... newsletter-post post">`
- 本文の入れ子: `article > div > div.available-content > div.body`
- `<main>` 要素は**存在しない**
- `div.post-content` も**存在しない**
- `paywall-title` クラスも**存在しない** (有料会員として読めているため)
- 見出しは `h2` のみ 6 個、`h3` は 0 個
- 画像 8 枚はすべて `./(1) How Spotify Ships..._files/xxx.jpg` の**ローカル相対パス**で、`_files` フォルダを参照する

**メタ情報の確定事項**:
- `<title>` は `(1) How Spotify Ships to 675 Million Users Every Week Without Breaking Things` (line 11)。先頭の `(1) ` はブラウザ未読通知数で、strip する必要がある。
- `<meta property="og:url" content="https://substack.com/home/post/p-193096414">` (line 66)
- `<link rel="canonical" href="https://substack.com/home/post/p-193096414">` (line 69)
- `<meta name="author" content="Substack">` (line 65)
- `og:title` は確認できる位置に無い (長い行に埋もれている可能性はあるが、信頼できる取得は困難)
- `article:published_time` メタは**存在しない**。Substack は出力していない。
- 本文中の公開日は `4月 09, 2026` のロケール依存表記のみで機械パース不可。

**運用上の重要な制約**:
Substack リーダー (`substack.com/home/post/p-xxx`) 経由で保存された HTML では、canonical / og:url が `substack.com/home/post/p-193096414` 形式になる。**元の `blog.bytebytego.com/p/...` URL を HTML から取得することは不可能**であり、ユーザー補完が必須である。これを CLI の `--source-url` オプションと Markdown 注記で吸収する。

## 4. 採用する方針

### 論点 A: UX 改善 (Must 1)

| # | 選択肢 | 判断 |
|---|---|---|
| A-1 | 対話モード | 却下 (スクリプト化できない) |
| A-2 | 位置引数を**必須化**し URL / ファイル / stdin のいずれかを明示 | **採用 (案 P、rev 3)** |
| A-3 | 完了時の保存先バンドルの絶対パスを明示 | 採用 |
| A-4 | `.env` 無しで動く (自動 provider 判定) | 採用 |
| A-5 | 進捗ログの視認性改善 | 部分採用 (rich は導入せず `click.echo` + 色のみ) |
| A-6 | 引数レスで最新記事を自動取得 | **却下 (rev 3)**。モードが増えるほど挙動予測が難しくなる。必要なら `run --count 1` で代替。 |

**CLI 引数の確定表 (rev 3)**:

```
bbtg-digest translate INPUT [--title TEXT]              # INPUT は必須 (URL / ファイル / "-")
                            [--published-at TEXT]
                            [--source-url URL]
                            [--provider P] [--model M]
                            [--output-dir DIR]
                            [--dry-run]
                            [--no-images]
                            [--image-describe]
bbtg-digest run [--count N] [--url URL] [--output-dir DIR]
                [--model M] [--provider P] [--compare] [--dry-run]    # 後方互換
bbtg-digest list [--count N]                                          # 後方互換
```

**引数レス時の挙動 (rev 3)**:
- `bbtg-digest` (引数レス) → click のヘルプを表示して exit (既定)。`invoke_without_command=True` は使わない。
- `bbtg-digest translate` (INPUT 省略) → click が `Missing argument 'INPUT'.` のエラーを返す (click 標準の挙動)。
- `bbtg-digest path.html` (サブコマンド省略) → click がサブコマンド名と誤解してエラーになる (受容)。
- ユーザーにはヘルプで「`bbtg-digest translate <URL または HTML ファイル>`」を最短の使い方として示す。

**rev 3 での簡略化**:
rev 2 にあった「引数レスで最新記事を自動取得」は廃止した。Must 1 の「簡単に使えるように」は「覚えることが少ない」と解釈し直し、モード数を減らすことを優先する。結果として、`translate` に `[INPUT]` (省略可) ではなく `INPUT` (必須) を持たせるだけで済み、`invoke_without_command` の複雑な分岐も不要になる。

### 論点 B: 有料記事対応 (Must 2)

**採用内容**:
1. `translate` サブコマンドの位置引数 (ファイル or `-`) で HTML を直接受け取る。
2. ファイル / stdin 経由は `_is_paid_article` を**呼ばない**。
3. Step 2 で `content/extractor.py` に `isolate_article_body` ヘルパーを追加。Step 3.8 の実サンプル解析結果に基づき、候補は以下の順序で試す (**既存実装の順序と揃える**)。
   1. `div.body` (Substack サンプルで最短経路)
   2. `<article>` (RSS 経由のフィードで使われる)
   3. `div.available-content` (Substack で存在することが確認できている中間コンテナ)
   4. `div.post-content` (旧 Substack 形式のレガシー候補)
   5. フォールバックとして入力 HTML 全体をそのまま使う
4. メタ情報抽出ヘルパー `extract_html_metadata` の仕様 (Substack サンプル準拠):
   - **タイトル**: `og:title` → `<title>`。後者の場合 `^\(\d+\)\s*` 正規表現で通知数プレフィックスを strip する。
   - **公開日**: `<meta property="article:published_time" content="...">` を探す。無ければ `None` を返し、CLI 側でファイル mtime またはユーザー入力で補完する。本文中のロケール依存日付は**採用しない**。
   - **Source URL**: `<link rel="canonical">` → `<meta property="og:url">` → 無ければ `None`。
5. **重要な制約**: Substack リーダー経由の HTML では canonical / og:url が `substack.com/home/post/p-xxx` 形式になり、元の `blog.bytebytego.com/p/...` URL を HTML から取るのは不可能である。ユーザーは `--source-url` オプションで元 URL を補完する必要がある。未指定時は canonical 値をそのまま使用し、出力 Markdown の冒頭に `> 注記: 原文 URL は Substack リーダー経由のリンクです。元 URL は不明。` のような注記を自動挿入する。
6. `--published-at` 未指定時はファイルの mtime を ISO 8601 で埋める。`--source-url` 未指定時は canonical / og:url を使い、それも無ければ `local-file:<絶対パス>` を入れる。

### 論点 C: 翻訳速度と品質

**C-1. セクション並列化 (採用)**:

`concurrent.futures.ThreadPoolExecutor` を採用する。同期 SDK との相性がよく、既存コードの変更範囲が最小である。

失敗時の挙動は **案 B (部分続行 + 英語原文代替)** を採用する。具体的には以下である。

- `executor.submit()` で各セクションの future を作り、**リスト順**で保持する (`executor.map` は使わない、失敗ハンドリングが難しいため)。
- 全 future を順に `future.result()` で取得する。
- 例外が出たセクションは catch し、以下のプレースホルダーを代わりに入れる:
  ```python
  TranslatedSection(
      heading_ja=f"[訳出失敗] {section.heading or '(イントロ)'}",
      content_ja=(
          f"> 翻訳エラー: {type(exc).__name__}: {exc}\n\n"
          f"以下は英語原文である。\n\n{section.content}"
      ),
      images=section.images,
      image_annotations=[],
  )
  ```
- 他のセクションは止めずに続行する。実行中の future はキャンセルせず最後まで回す (`cancel_futures=False` 相当)。
- 失敗セクションが 1 件以上あった場合、`summary` の冒頭に `> 注意: N 個のセクションで翻訳エラーが発生しました。該当セクションは英語原文で代替してあります。` を自動挿入する。
- 並列度の既定は環境変数 `BBTG_CONCURRENCY` → プロバイダー既定テーブル (gemini=4, claude=2, openai=3, claude-code=1) → 4 の順。`BBTG_CONCURRENCY=1` で完全逐次に戻せる。

**C-2. Google 翻訳 API 却下の理由**:

bbtg-digest の出力は「翻訳 + 要約 + 解説」であり、翻訳 API 単体では解説文を生成できない。LLM を残したまま翻訳 API を併用しても LLM 側が律速となり所要時間は縮まない。C-1 の並列化と C-3 の自動判定で代替する。

**C-3. 推奨デフォルトプロバイダー (自動判定)**:

`Config.resolved_provider()` を新設し、優先順位:
1. `BBTG_PROVIDER` 環境変数 or CLI `--provider` が明示指定 → そのまま使う
2. `GOOGLE_API_KEY` → `gemini`
3. `ANTHROPIC_API_KEY` → `claude`
4. `OPENAI_API_KEY` → `openai`
5. `shutil.which("claude")` が non-None → `claude-code`
6. どれも無し → `ConfigError("API キーが設定されていません。.env に GOOGLE_API_KEY 等を設定するか、claude CLI をインストールしてください")` を raise

### 論点 D: 画像の日本語化 (Want)

| # | 選択肢 | 判断 |
|---|---|---|
| D-1 | Mermaid プロンプト強化 | 採用 (主) |
| D-2 | Vision で画像解説テーブル併記 | 採用 (補、**opt-in**) |
| D-3 | 画像自体を日本語化再生成 | 却下 (O1) |

**D-2 は opt-in (案 B)**: 既定は無効。`--image-describe` フラグ有効時のみ Vision で日本語解説を生成する。API 呼び出し回数とコストの増加を明示的な同意の下で行うため。

### 論点 G: 出力バンドル構造 (rev 3 新設、Must 3)

rev 2 までは `output/2026-04-09-slug.md` 1 枚の Markdown ファイルを書き出し、画像は本文中の URL 参照のまま残していた。この形だと「公開先に持っていく」ときに画像ホスティングが別途必要になり、有料記事由来の HTML の場合は画像が `./..._files/` 以下のローカル相対参照になっているため別のマシンではそもそも開けない。

rev 3 では、1 記事につき 1 ディレクトリをバンドルとして書き出す。

**ディレクトリ構造**:

```
output/
└── 2026-04-09-how-spotify-ships-to-675-million-users/
    ├── article.md       # 本文。画像は ./images/01-xxx.jpg 形式の相対参照
    ├── images/
    │   ├── 01-7fba98e1-04eb.jpg
    │   ├── 02-b84eb1d0-84de.png
    │   └── ...
    └── metadata.json    # 原文 URL / 公開日 / タイトル / provider / 翻訳日時 / 注記
```

**画像ファイル名ルール (案 α)**:
- 記事内の出現順で `01-`, `02-` ... のゼロ詰め 2 桁 prefix を付ける
- 元ファイル名 (URL のパスの basename、または ローカル相対パスの basename) をスラッグ化する
  - 小文字化、`[^a-z0-9.-]` を `-` に置換、先頭末尾の `-` を trim、長さ上限 40 文字
- 拡張子は `mimetypes.guess_extension(mime_type)` で MIME から決定 (`.jpg`, `.png`, `.webp` など)
- 例: `./(1) How Spotify Ships..._files/7fba98e1-04eb-4ed8-b29b-b3c5eb7ad017_1232x664.jpg` → `01-7fba98e1-04eb-4ed8-b29b-b3c5eb7ad017_1232x664.jpg` (スラッグ化後は `01-7fba98e1-04eb-4ed8-b29b-b3c5eb7ad017-1232x664.jpg`)
- 衝突時は末尾に `-dup1`, `-dup2` を付けて回避 (同じ画像を同じ記事で二回使っても別名で保存する)

**画像取得のタイミング**:
- Step 0 で新設する `fetch_image_bytes` を流用する。各画像に対して `(bytes, mime_type)` を得て、`output/<slug>/images/<num>-<name>.<ext>` に書き込む。
- リモート URL の場合は HTTP 取得 (User-Agent 付き)、ローカル相対パスの場合は `Article.source_dir` 基準で解決する。
- 取得に失敗した画像はスキップし、本文から該当 `![](...)` を削除する代わりに `> [画像取得失敗: <元 src>]` の注記を残す。記事全体を fail にしない。

**Markdown 内の画像参照**:
- `output/markdown.py` が画像を描画する際、`image.saved_filename` を見て `./images/{saved_filename}` の相対パスを書く。
- これにより `article.md` 単体を別マシンにコピーしても、`images/` フォルダと一緒にコピーすれば開ける。

**metadata.json の内容**:
```json
{
  "title_ja": "...",
  "title_original": "...",
  "source_url": "https://substack.com/home/post/p-193096414",
  "source_url_notice": "原文 URL は Substack リーダー経由のリンクです。元 URL は不明。",
  "published_at": "2026-04-09T00:00:00+09:00",
  "provider": "gemini",
  "model": "gemini-2.5-flash",
  "translated_at": "2026-04-09T02:50:00+09:00",
  "image_count": 8,
  "section_count": 5,
  "failed_sections": 0
}
```

**変更影響**:
- `src/bbtg_digest/output/bundler.py` を新設する。`write_bundle(article: TranslatedArticle, out_root: Path, source_base_dir: Path | None = None) -> Path` を公開する。戻り値はバンドルディレクトリの絶対パス。
- 既存の `src/bbtg_digest/output/writer.py` は非推奨とするが、`run` / 後方互換路から参照される可能性があるため**削除せず残す**。`run` コマンドも内部で `write_bundle` を使うよう差し替える (挙動変更: 既存ユーザーも rev 3 からバンドル形式になる)。
- `src/bbtg_digest/output/markdown.py` は `render_markdown(article, images_relative_dir="./images")` のように image prefix を引数で受けるよう拡張する。
- `src/bbtg_digest/content/models.py` の `Image` に `saved_filename: str = ""` と `download_failed: bool = False` を追加する。

**後方互換に関する注意**:
既存ユーザーの `output/` 配下には `2026-04-01-xxx.md` 形式のフラットファイルが残っている。rev 3 以降の新規書き出しはディレクトリ形式になる。既存ファイルは削除せず、新旧が `output/` 配下に共存する。

### 論点 E: 実装順序

| Step | 名称 | 前提 Step |
|---|---|---|
| 0 | Gemini `Part.from_uri` バグ修正 + 画像フェッチャ新設 | なし |
| 1 | プロバイダー自動判定 | なし |
| 2 | extractor リファクタ (isolate_article_body / extract_html_metadata) | なし |
| **2.5** | **出力バンドル新設 (`output/bundler.py`) + markdown 画像パス相対化** | **Step 0 (画像バイト取得)** |
| 3 | `translate` サブコマンド新設 (INPUT 必須) | Step 1, 2, 2.5 |
| 4 | セクション翻訳の並列化 (部分続行) | Step 3 |
| 5 | プロンプト強化 (MERMAID / SECTION) | なし |
| 6 | 画像 Vision 解説 (opt-in) | Step 0 (画像バイト取得経路を再利用) |
| 7 | ドキュメント更新 | Step 1-6 |
| 8 | テスト整備 (conftest / pytest 設定) | Step 1-6 |

Must 1 / Must 2 / Must 3 は Step 0-4 で完了する。W1 は Step 5-6 で完了する。

### 論点 F: 非機能要件・リスク

| 区分 | リスク | 緩和策 |
|---|---|---|
| API レート制限 | gemini 無料枠 60 RPM, claude / openai のトークン上限 | プロバイダー既定 concurrency を低めに設定。既存の指数的 `time.sleep` リトライを活かす。 |
| HTML 入力の script 等残存 | Markdown 出力時の可読性低下 | `isolate_article_body` の前段で `script / style / iframe / noscript / svg` を `decompose()` する。 |
| 巨大 HTML 入力 | メモリ・速度影響 | 上限を **30 MB** に設定 (実サンプル 389 KB を基準に十分な余裕)。`Path.stat().st_size > 30 * 1024 * 1024` でエラー終了。stdin は累積 30 MB で打ち切る。 |
| 並列化の順序非決定性 | ログが混じって読みにくい | futures をリスト順に保持し、結果順序は維持。ログには `[sec k/N 開始/完了 (Xs)]` 形式で連番を付ける。 |
| 既存 `run` との引数整合 | 既存ユーザーへの影響 | `run` / `list` は残す。`--compare` は `run` にのみ提供 (translate には実装しない)。 |
| claude-code フォールバックの副作用 | ローカル Claude Code セッション汚染 | 既存実装通り `DISABLE_OMC=1 OMC_SKIP_HOOKS=all` を継承。ログに「claude-code 経由で実行中」と明示。 |
| プロンプト変更による出力差 | 既存 output との diff | スナップショット比較はしない (O7)。diff は目視で確認。 |

## 5. 実装ステップ

### Step 0: Gemini `Part.from_uri` バグ修正と画像フェッチャ新設

**前提**: なし (既存バグ修正、新機能の土台)。

**目的**: `src/bbtg_digest/translator/providers/gemini.py:46-69` の `Part.from_uri(file_uri=...)` を `Part.from_bytes(data=..., mime_type=...)` に切り替え、既存の Mermaid 生成を実際に動作するようにする。さらに Step 6 で新設する `describe_image_ja` の土台も整える。

**変更するファイル**:
- `src/bbtg_digest/content/image_fetcher.py` (新規)
  - `fetch_image_bytes(image_src: str, base_dir: Path | None = None) -> tuple[bytes, str]` を実装。
  - リモート URL (`http://` / `https://`) → `urllib.request.urlopen(Request(url, headers={"User-Agent": "bbtg-digest/1.0"}), timeout=30).read()` で取得。
  - ローカル相対パス → `base_dir` がある場合は `(base_dir / image_src).read_bytes()`、絶対パスは `Path(image_src).read_bytes()`。
  - `mimetypes.guess_type(image_src)[0]` で MIME タイプ推測。`None` なら `image/png` にフォールバック。
  - 戻り値は `(bytes, mime_type)`。
- `src/bbtg_digest/translator/providers/base.py`
  - `LLMProvider` Protocol に `generate_with_image(prompt: str, image_bytes: bytes, mime_type: str) -> str` を追加 (Optional メソッド扱いのため Protocol には含めず、`hasattr` でのダックタイプ判定を継続する選択肢もあるが、**明示的に含める**方を採用し型チェックしやすくする)。
- `src/bbtg_digest/translator/providers/gemini.py`
  - `generate_with_image` のシグネチャを `(self, prompt: str, image_bytes: bytes, mime_type: str = "image/png") -> str` に変更。
  - `contents=[Part.from_bytes(data=image_bytes, mime_type=mime_type), prompt]` に書き換える。
  - リトライロジックは既存のまま維持。
- `src/bbtg_digest/translator/client.py`
  - `TranslatorClient.generate_with_image` のシグネチャも `(prompt, image_bytes, mime_type)` に合わせる。
- `src/bbtg_digest/translator/processor.py`
  - `_generate_mermaid(image_url)` を `_generate_mermaid(image_src, base_dir)` に変更。内部で `fetch_image_bytes` を呼び、バイト列と MIME タイプを `generate_with_image` に渡す。
  - `process()` で `article.raw_html` を食った元の HTML ファイルパスを知る必要があるため、`Article` に `source_dir: Path | None = None` フィールドを追加する (models.py も更新)。RSS / URL 経由では `None`、ファイル経由ではその HTML のディレクトリを渡す。

**受け入れ基準**:
- 既存 RSS 経由の記事で Mermaid 生成が成功する (少なくとも 1 画像で Mermaid 出力が生成されることを目視で確認)。
- `tmp/paid-sample-spotify.html` のローカル相対パス画像 (`./(1) ..._files/xxx.jpg`) を `fetch_image_bytes(image_src, base_dir=tmp/)` に食わせるとバイト列と MIME タイプが返る。
- 単体テストで「リモート URL / ローカル相対パス / 絶対パス / 不正 URL」の 4 パターンが期待通り動く。

**検証手順**:
```
uv run pytest tests/test_image_fetcher.py -v
uv run bbtg-digest run --count 1   # RSS 経由で Mermaid が実際に生成されることを output md で確認
```

### Step 1: プロバイダー自動判定

**前提**: なし。

**目的**: `.env` が無くても動く UX を実現する (A-4)。

**変更するファイル**:
- `src/bbtg_digest/config.py`
  - `class ConfigError(Exception): pass` を追加。
  - `Config.from_env` 内の `os.environ.get("BBTG_PROVIDER", "gemini")` を `os.environ.get("BBTG_PROVIDER", "")` に変更 (ハードコードの `"gemini"` を除去)。
  - `Config.resolved_provider()` クラスメソッドを追加。優先順位は論点 C-3 通り。
  - `Config.from_env` の最後に `if not config.provider: config.provider = Config.resolved_provider()` を追加。
- `src/bbtg_digest/translator/client.py`
  - 挙動変更なし (呼び出し側で既に具体名に解決済みになる)。
- `tests/test_config_provider_resolution.py` (新規)
  - 環境変数の組み合わせ真理値表 (GOOGLE のみ / ANTHROPIC のみ / OPENAI のみ / 全部無し+claude あり / 全部無し+claude 無し / 明示指定 BBTG_PROVIDER=openai) の 6 パターンをテストする。
  - `shutil.which` は `monkeypatch` でモックする。

**受け入れ基準**:
- 6 パターンすべてで期待通りの provider が返る。
- API キーもなく `claude` CLI も無い環境で `Config.from_env()` が `ConfigError` を raise し、エラーメッセージに対処方法が書かれている。
- 既存ユーザー (`BBTG_PROVIDER=gemini`) の挙動が変わらない。

**検証手順**:
```
uv run pytest tests/test_config_provider_resolution.py -v
```

### Step 2: HTML 本文特定ヘルパーのリファクタ

**前提**: なし。

**目的**: `cli.py::_process_url` の重複ロジックを `content/extractor.py` に移し、HTML ファイル / stdin 入力からも使えるようにする。論点 B の 3-5 を実現する。

**変更するファイル**:
- `src/bbtg_digest/content/extractor.py`
  - `isolate_article_body(html: str) -> str` を新設。候補順は論点 B 採用内容通り:
    1. `soup.select_one("div.body")`
    2. `soup.find("article")`
    3. `soup.select_one("div.available-content")`
    4. `soup.select_one("div.post-content")`
    5. フォールバックとして入力 HTML 全体
  - 見つかった要素に対し、事前に `for tag in body.find_all(["script", "style", "iframe", "noscript", "svg"]): tag.decompose()` で不要要素を除去する。
  - `extract_html_metadata(html: str) -> dict[str, str | None]` を新設。戻り値 `{"title": ..., "published_at": ..., "source_url": ...}`。論点 B-4 の仕様通り:
    - `title`: `og:title` → `<title>` (後者は `re.sub(r"^\(\d+\)\s*", "", title)` で前置 strip)。
    - `published_at`: `meta[property="article:published_time"]` の content を ISO として返す。無ければ `None`。
    - `source_url`: `link[rel="canonical"][href]` → `meta[property="og:url"]` → `None`。
- `src/bbtg_digest/cli.py`
  - `_process_url` の本文特定ロジックを `isolate_article_body` + `extract_html_metadata` 呼び出しに置き換える。挙動は従来通り維持する。
- `tests/test_extractor_isolate.py` (新規)
  - `tmp/paid-sample-spotify.html` を食わせ、`div.body` 経由で本文が取れることを確認する。
  - `extract_html_metadata` が Spotify サンプルで `title="How Spotify Ships..."` (通知数 `(1) ` が strip されている)、`source_url="https://substack.com/home/post/p-193096414"`、`published_at=None` を返すことを確認する。

**受け入れ基準**:
- `tmp/paid-sample-spotify.html` が本文抽出に成功する。
- `<script>` / `<style>` / `<iframe>` が除去されている。
- 既存 RSS 経由の `_process_url` 挙動が変わらない (回帰なし)。

**検証手順**:
```
uv run pytest tests/test_extractor_isolate.py -v
uv run bbtg-digest run --url "https://blog.bytebytego.com/p/<既存無料記事>" --dry-run
```

### Step 2.5: 出力バンドル新設 (Must 3)

**前提**: Step 0 (`fetch_image_bytes` による画像バイト取得)。

**目的**: 論点 G の「1 記事 1 ディレクトリ」バンドルを実現する。Markdown + 画像 + metadata.json を 1 つのフォルダにまとめ、そのまま公開先へ運べる形にする。

**変更するファイル**:
- `src/bbtg_digest/output/bundler.py` (新規)
  - 公開 API: `write_bundle(article: TranslatedArticle, out_root: Path, source_base_dir: Path | None = None, provider_name: str = "", model_name: str = "") -> Path`
  - 処理フロー:
    1. スラッグと日付からバンドルディレクトリ名を決める (`{YYYY-MM-DD}-{slug}`)。既存の `output/writer.py` のスラッグ生成関数があれば流用する。
    2. `out_root / "{date}-{slug}"` と `out_root / "{date}-{slug}" / "images"` を `mkdir(parents=True, exist_ok=True)` で作る。既存ディレクトリが存在する場合は**上書き**する (画像も含めて)。破壊的動作を避けたいケースは `--output-dir` で別名指定する運用。
    3. 記事内の各 `Image` について以下を行う:
       - `fetch_image_bytes(image.url, base_dir=source_base_dir)` を呼び、`(bytes, mime_type)` を得る
       - 失敗した画像は `image.download_failed = True` を立て、`image.saved_filename = ""` のまま次へ
       - 成功した画像は `_make_image_filename(index, image.url, mime_type)` で保存ファイル名を決定し、`images/<name>` に書き込む
       - `image.saved_filename = "<name>"` をセット
    4. `output/markdown.py::render_markdown(article, images_relative_dir="./images")` を呼び、本文 Markdown を生成する (後述のとおり markdown.py は改修する)
    5. `article.md` を `out_root / "{date}-{slug}" / "article.md"` に書き込む
    6. `metadata.json` を作成してバンドル直下に書き込む (論点 G のフォーマット)
    7. バンドルディレクトリの絶対パスを返す
  - 内部ヘルパー: `_make_image_filename(index: int, image_src: str, mime_type: str) -> str`
    - `index` は 1 始まり、ゼロ詰め 2 桁
    - basename を取り出し、小文字化、`[^a-z0-9.-]` を `-` に置換、先頭末尾 `-` trim、長さ上限 40 文字
    - 拡張子は `mimetypes.guess_extension(mime_type)` で決定 (`.jpeg` を `.jpg` に正規化)
    - 結果: `f"{index:02d}-{slug}{ext}"`
  - 内部ヘルパー: `_write_metadata(path: Path, article: TranslatedArticle, provider_name: str, model_name: str) -> None`
    - `json.dumps(..., ensure_ascii=False, indent=2)` で書き込む
    - `translated_at` は `datetime.now(timezone.utc).astimezone().isoformat()` で現地時刻付きの ISO 8601 にする
- `src/bbtg_digest/output/markdown.py` の改修
  - `render_markdown` のシグネチャを `render_markdown(article: TranslatedArticle, images_relative_dir: str = "./images") -> str` に変更
  - 画像描画時、`image.saved_filename` が空でなければ `![alt]({images_relative_dir}/{saved_filename})` の形で書く
  - `image.download_failed` が True の場合は `> [画像取得失敗: {元 src}]` の注記を書く
  - 従来通り `source_url_notice` の冒頭注記は継続
- `src/bbtg_digest/output/writer.py`
  - 既存の `write_markdown(markdown: str, ...) -> Path` は**残す**。`run` コマンドの後方互換用途で使われているため。
  - ただし新しい `translate` コマンドは `writer.py` ではなく `bundler.py` を使う。
  - `run` コマンドも内部的に `write_bundle` に差し替える (rev 3 の挙動変更: 既存ユーザーも同一形式のバンドルを受け取る)。
- `src/bbtg_digest/content/models.py`
  - `Image` に `saved_filename: str = ""` と `download_failed: bool = False` を追加
- `tests/test_bundler.py` (新規)
  - ダミー `TranslatedArticle` (画像 3 枚、2 枚は成功 URL、1 枚は存在しない URL) を `write_bundle` に食わせる
  - バンドルディレクトリができ、`article.md` / `images/01-*.jpg` / `images/02-*.png` / `metadata.json` が生成されることを確認
  - 失敗した画像は `> [画像取得失敗: ...]` として Markdown に現れ、`images/` には保存されていないことを確認
  - `metadata.json` をパースして `image_count = 2` (成功のみカウント) を確認

**受け入れ基準**:
- `output/2026-04-09-how-spotify-ships.../article.md` と同階層の `images/` がバンドルとして生成される
- `article.md` 内の画像参照が `./images/01-xxx.jpg` 形式になっている
- `metadata.json` に原文 URL / 公開日 / provider / section_count / failed_sections が入っている
- 画像取得に失敗しても全体は fail せず、該当画像のみ注記に置き換わる
- 同じスラッグで再実行するとバンドルディレクトリが上書きされる (テストで確認)

**検証手順**:
```
uv run pytest tests/test_bundler.py -v
# 手動: 既存 RSS 経由の run コマンドでバンドル形式が生成されることを確認
uv run bbtg-digest run --count 1
ls output/
```

### Step 3: `translate` サブコマンド新設 (INPUT 必須)

**前提**: Step 1 (provider 自動判定), Step 2 (extractor ヘルパー), Step 2.5 (出力バンドル)。

**目的**: Must 1 / Must 2 / Must 3 の UX を実現する。

**変更するファイル**:
- `src/bbtg_digest/cli.py`
  - 既存の `@click.group` はそのまま (フラグ追加なし)。引数レスでは click がヘルプを表示する。
  - 新規コマンド `translate` を追加:
    ```python
    @main.command()
    @click.argument("input_arg", metavar="INPUT", type=str)  # required=True (デフォルト)
    @click.option("--title", default=None, help="タイトルを上書きする")
    @click.option("--published-at", "published_at", default=None, help="公開日を上書きする (ISO 8601)")
    @click.option("--source-url", "source_url", default=None, help="原文 URL を上書きする")
    @click.option("--provider", "-P", default=None)
    @click.option("--model", default=None)
    @click.option("--output-dir", "-o", default=None, help="バンドルの出力先ルート (既定: output/)")
    @click.option("--dry-run", is_flag=True)
    @click.option("--no-images", is_flag=True, help="画像のダウンロード・Mermaid 化・Vision 解説をすべて無効化する")
    @click.option("--image-describe", is_flag=True, help="Vision 対応プロバイダーで画像の日本語解説を生成する (既定無効)")
    def translate(input_arg, ...): ...
    ```
  - 内部関数 `_resolve_input(input_arg: str) -> tuple[str, object]` を追加 (Critical #1 方針、click の組み込み `File` / `Path` は使わない):
    - `input_arg == "-"` → `("stdin", sys.stdin.read())`
    - `input_arg.startswith(("http://", "https://"))` → `("url", input_arg)`
    - `Path(input_arg).is_file()` → `("file", Path(input_arg).resolve())`
    - それ以外 → `raise click.UsageError(f"URL でもファイルでもない: {input_arg}")`
    - 注: `None` は受け取らない (click が `Missing argument 'INPUT'.` で弾くため)
  - `_build_article_from_html(html: str, base_dir: Path | None, cli_title, cli_published_at, cli_source_url, file_mtime: datetime | None) -> Article` を追加:
    - `isolate_article_body` + `extract_html_metadata` を呼ぶ
    - CLI 引数で上書き。未指定時は canonical / `file_mtime` / `local-file:<絶対パス>` で補完
    - 有料記事判定は**スキップ**する
    - `Article.source_dir = base_dir` をセット
  - **Markdown 注記**: `source_url` が `substack.com/home/post/p-` を含む場合、`TranslatedArticle.source_url_notice = "原文 URL は Substack リーダー経由のリンクです。元 URL は不明。"` をセットする (`output/markdown.py` が冒頭に `> 注記: ...` を書く)
  - stdin 入力は累積 30 MB で打ち切り。ファイル入力は `stat().st_size > 30 * 1024 * 1024` でエラー終了。
  - 翻訳後は `output/bundler.py::write_bundle(translated_article, out_root, source_base_dir=base_dir, provider_name=..., model_name=...)` を呼び、返り値のバンドルディレクトリ絶対パスを `click.echo(f"バンドル保存先: {bundle_path}")` で表示する。
- `src/bbtg_digest/content/models.py`
  - `Article` に `source_dir: Path | None = None` を追加 (Step 0 で済んでいれば重複不要)
  - `TranslatedArticle` に `source_url_notice: str = ""` を追加
- `tests/test_cli_dispatch.py` (新規)
  - `_resolve_input` の 4 パターン (`"-"` / URL / 既存ファイル / 不正入力) をテスト
  - 不正入力で `click.UsageError` が出ることを確認
  - `None` は click の自動エラーなので pytest でのテストは不要 (click 側で担保)

**受け入れ基準**:
- `bbtg-digest translate tmp/paid-sample-spotify.html`: 指定ファイルを翻訳してバンドル書き出し
- `cat tmp/paid-sample-spotify.html | bbtg-digest translate -`: stdin 経由で翻訳
- `bbtg-digest translate https://blog.bytebytego.com/p/foo`: URL 経由で翻訳
- `bbtg-digest translate` (INPUT 省略): `Missing argument 'INPUT'.` のエラーが出る (click 標準挙動)
- `bbtg-digest` (サブコマンド省略): click のヘルプが表示される
- `--title` / `--published-at` / `--source-url` で上書き可能
- `tmp/paid-sample-spotify.html` を食わせても paywall 判定が走らず、翻訳が完走する
- Substack リーダー経由の HTML で、出力 Markdown の冒頭に原文 URL 注記が自動挿入される
- 30 MB 超のファイルはエラー終了する
- 既存の `bbtg-digest run` / `list` が従来通り動作する (出力形式はバンドル化されるが、引数と挙動は互換)
- `bbtg-digest path.html` (サブコマンド省略) は click のエラーが出る (A-2 の制約受容)

**検証手順**:
```
uv run bbtg-digest translate tmp/paid-sample-spotify.html         # 有料記事 HTML
cat tmp/paid-sample-spotify.html | uv run bbtg-digest translate - # stdin
uv run bbtg-digest translate https://blog.bytebytego.com/p/<無料記事>
uv run bbtg-digest run --count 1                                  # 後方互換 (バンドル出力)
uv run bbtg-digest list --count 5                                 # 後方互換
uv run pytest tests/test_cli_dispatch.py -v
# 生成されたバンドルディレクトリを開いて article.md と images/ を目視
open output/<date>-<slug>/
```

### Step 4: セクション翻訳の並列化 (部分続行)

**前提**: Step 3 (CLI から `max_workers` を渡すため、`Config.concurrency` を経由する)。

**目的**: 体感速度改善と、失敗時のユーザー体験向上。

**変更するファイル**:
- `src/bbtg_digest/config.py`
  - `Config` に `concurrency: int | None = None` を追加。`from_env` で `BBTG_CONCURRENCY` を読み int 変換する (空なら None)。
- `src/bbtg_digest/translator/processor.py`
  - `TranslationProcessor.__init__(self, client, max_workers: int | None = None)` にする。`None` の場合はプロバイダー名既定テーブル `{"gemini": 4, "claude": 2, "openai": 3, "claude-code": 1}` から引く。不明プロバイダーは 4。
  - `process()` の Stage 2 を `concurrent.futures.ThreadPoolExecutor(max_workers=max_workers)` に書き換える。`executor.submit` で各セクションを投入し、`futures: list[Future]` でリスト順に保持する (`executor.map` は使わない、失敗ハンドリングが難しいため)。
  - 全 future を順に `future.result()` で取得する。例外時は catch してプレースホルダーを入れる (論点 C-1 のコード例通り)。他 future はキャンセルせず最後まで回す。
  - **Mermaid 生成の位置は従来通りセクション内**に維持する (Critical #5 案 A)。`_translate_section` の後半で既存通り画像ループを回す構造を変えない。
  - 失敗セクションが 1 件以上あった場合、`summary` の冒頭に `> 注意: N 個のセクションで翻訳エラーが発生しました。該当セクションは英語原文で代替してあります。` を挿入する。
  - ログを `[sec k/N 開始]` `[sec k/N 完了 (Xs)]` 形式で stderr に出す。
- `src/bbtg_digest/cli.py`
  - `TranslationProcessor` 生成時に `max_workers=config.concurrency` を渡す (`run` と `translate` 両方)。
- `tests/test_processor_parallel.py` (新規)
  - ダミー LLMProvider (`generate` が `time.sleep(0.2)` で 0.2 秒かける) を使い:
    - 5 セクションで `max_workers=1` 時の所要時間 ≒ 1.0 秒
    - 5 セクションで `max_workers=5` 時の所要時間 ≦ 0.5 秒
    - 1 セクションだけ `RuntimeError` を投げた時、出力は 5 セクション分揃っており、該当セクションの `content_ja` に `翻訳エラー` 文字列が含まれ、summary 冒頭に `注意:` 注記がある
    - 順序がセクション入力順と一致する

**受け入れ基準**:
- 逐次と比べて所要時間が概ね半減する (上記テストで確認)。
- 失敗セクションがあっても全体 fail せず Markdown が生成される。
- 失敗セクションは「英語原文 + エラーコメント」で代替される。
- 順序は入力順が維持される。
- `BBTG_CONCURRENCY=1` で逐次動作に戻せる。

**検証手順**:
```
uv run pytest tests/test_processor_parallel.py -v
BBTG_CONCURRENCY=1 time uv run bbtg-digest run --count 1
time uv run bbtg-digest run --count 1
```

### Step 5: プロンプト強化

**前提**: なし。

**目的**: W1 の前半 (Mermaid 日本語ラベル比率向上) を達成し、画像が無いセクションでも `### 画像注釈` の出力ブレを減らす。

**変更するファイル**:
- `src/bbtg_digest/translator/prompts.py`
  - `MERMAID_PROMPT` を強化。Before / After の 1 行差分例:
    - **Before**: `ノード名やラベルを日本語にする（技術用語は除く）`
    - **After**: `ノード名・矢印ラベル・サブグラフタイトル・ノード内文章はすべて日本語にする。英語のまま残すのは固有名詞 (Postgres, Kafka, Debezium, gRPC, HTTP, TCP, JSON, OAuth, AWS, Kubernetes 等) のみとする。迷ったら日本語を優先する。`
  - `SECTION_PROMPT` を `image_context` が空のとき `### 画像注釈` セクションを出力しないよう条件分岐する。`{image_context}` が空のパターン用のテンプレを別定数にし、`_translate_section` で分岐選択するのが分かりやすい。
- `src/bbtg_digest/translator/processor.py`
  - `_translate_section` で `image_context` が空の時は `### 画像注釈` の検索を省き、`content_ja` は `### 解説` 以降すべてを取る。

**受け入れ基準**:
- Mermaid 出力のサンプルで日本語ラベルが含まれる率が改善する (5 記事サンプルで目視)。
- 画像が無いセクションで `content_ja` が空になる回帰が起きない。

**検証手順**:
```
uv run bbtg-digest translate <画像なし記事>
uv run bbtg-digest translate <画像あり記事>
```

### Step 6: 画像 Vision 解説 (opt-in)

**前提**: Step 0 (`fetch_image_bytes` と `generate_with_image(bytes, mime_type)` シグネチャ)。

**目的**: W1 の後半。Mermaid 化できない画像にも日本語解説を付ける選択肢を提供する (opt-in)。

**変更するファイル**:
- `src/bbtg_digest/translator/prompts.py`
  - `IMAGE_DESCRIBE_PROMPT` を新設。「画像に含まれる主な要素と、図が何を説明しているかを 2-3 行の日本語で述べよ。英語テキストがあれば日本語訳を括弧で併記せよ」。
- `src/bbtg_digest/translator/providers/gemini.py`
  - 新規メソッド `describe_image_ja(self, image_bytes: bytes, mime_type: str) -> str` を追加。`generate_with_image(IMAGE_DESCRIBE_PROMPT, image_bytes, mime_type)` を呼ぶ。
- `src/bbtg_digest/content/models.py`
  - `Image` に `ja_description: str = ""` を追加。
- `src/bbtg_digest/translator/processor.py`
  - `TranslationProcessor.__init__` に `image_describe: bool = False` を追加。
  - Mermaid 生成で SKIP された画像に対し、`image_describe` が True かつプロバイダーが `describe_image_ja` を持つ場合のみ `fetch_image_bytes` → `describe_image_ja` を呼び、`Image.ja_description` に格納する。
- `src/bbtg_digest/output/markdown.py`
  - `image.ja_description` が空でなければ、画像行の直下に `> 図の要約: {ja_description}` を描画する。
- `src/bbtg_digest/cli.py`
  - `translate` コマンドの `--image-describe` フラグを `TranslationProcessor(image_describe=...)` に渡す。既定は `False`。
- `tests/test_markdown_image_description.py` (新規)

**受け入れ基準**:
- `--image-describe` なしでは Vision 解説生成が**呼ばれない** (API 呼び出し回数で検証)。
- `--image-describe` あり、Vision 対応プロバイダーで Mermaid SKIP の画像に日本語解説が付く。
- 非対応プロバイダー + `--image-describe` の組合せではエラーにならず、単に解説が付かない (警告ログのみ)。
- `--no-images` と `--image-describe` が同時指定された場合は `--no-images` を優先し、Mermaid 生成も解説生成も行わない。ヘルプテキストに明記。

**検証手順**:
```
uv run bbtg-digest translate <画像あり記事> --image-describe
uv run bbtg-digest translate <画像あり記事>                  # 既定: 解説なし
uv run bbtg-digest translate <画像あり記事> --no-images --image-describe   # no-images 優先
uv run pytest tests/test_markdown_image_description.py -v
```

### Step 7: ドキュメント更新

**前提**: Step 1-6。

**目的**: 新 UX の発見容易性を担保する。

**変更するファイル**:
- `CLAUDE.md` (ルート): 新コマンド例を 4-5 行で追記。
- `README.md` (無ければ新規): 4 パターン (引数なし / ファイル / stdin / URL) のサンプル、有料記事運用手順 (ブラウザの「Save as Webpage, Complete」→ `translate path.html`)、provider 自動判定の挙動、並列度 / 失敗セクション挙動、画像 Vision 解説の opt-in 説明。
- `.env.example`: `BBTG_PROVIDER=gemini` 行に「未指定時は自動判定される」コメントを追記。

**受け入れ基準**:
- README を読むだけで新規ユーザーが 3 分以内に最初の翻訳を実行できる。

**検証手順**: 手動レビュー。

### Step 8: テスト整備 (conftest と pytest 設定)

**前提**: Step 1-6 (各 Step で既にテストを追加済み、ここでは統合と pytest 設定のみ)。

**目的**: 統合的にテストが走るようにする。

**変更するファイル**:
- `tests/__init__.py` (新規、空)
- `tests/conftest.py` (新規): 共通フィクスチャ (ダミー HTML、ダミー LLMProvider、Spotify サンプル fixture path)。
- `pyproject.toml` に `[tool.pytest.ini_options]` セクションを追加し `testpaths = ["tests"]` を設定。

**受け入れ基準**:
- `uv run pytest` が全パス。

**検証手順**:
```
uv run pytest -v
```

## 6. 受け入れ基準 (全体)

| 区分 | 基準 | 計測方法 |
|---|---|---|
| Step 0 | 既存 RSS 経由の記事で Gemini Mermaid 生成が実際に動く | 出力 Markdown を目視 |
| Step 0 | `tmp/paid-sample-spotify.html` のローカル相対パス画像が `fetch_image_bytes` でバイト列化できる | ユニットテスト |
| Must 1 | `bbtg-digest translate tmp/paid-sample-spotify.html` で翻訳できる | 手動実行 |
| Must 1 | `cat foo.html \| bbtg-digest translate -` で翻訳できる | 手動実行 |
| Must 1 | `bbtg-digest translate https://blog.bytebytego.com/p/foo` で翻訳できる | 手動実行 |
| Must 1 | `bbtg-digest translate` (INPUT 省略) は click のエラーで弾かれる | 手動実行 |
| Must 1 | `.env` が無く `claude` CLI がある環境でゼロセットアップで動く | 環境変数を全て外して実行 |
| Must 2 | `tmp/paid-sample-spotify.html` が paywall 判定に当たらず翻訳が完走する | 手動実行 |
| Must 2 | Substack リーダー経由 HTML の出力 Markdown に `> 注記: 原文 URL は Substack リーダー経由のリンクです。元 URL は不明。` が自動挿入される | 出力 Markdown を目視 |
| Must 3 | 翻訳成功時、`output/<YYYY-MM-DD>-<slug>/` ディレクトリに `article.md`, `images/`, `metadata.json` が生成される | `ls` と目視 |
| Must 3 | `article.md` の画像参照が `./images/01-xxx.jpg` の相対パスになっている | 目視 |
| Must 3 | `metadata.json` に `source_url` / `published_at` / `provider` / `section_count` / `failed_sections` が入っている | `jq` で確認 |
| Must 3 | 画像取得に失敗しても全体 fail せず、該当画像は `> [画像取得失敗: ...]` 注記で代替される | pytest |
| Must 3 | バンドルディレクトリを別フォルダへ `cp -r` して `article.md` を開くと画像が正しく表示される | 手動確認 |
| 速度 | 5 セクション以上の記事で、`BBTG_CONCURRENCY=1` と既定の所要時間を比較し 50% 以下になる | `time` で計測 |
| 堅牢性 | 1 セクションだけ失敗させたユニットテストで、他セクションが保存され、該当セクションは英語原文 + エラーコメントで代替される | pytest |
| 堅牢性 | 順序がセクション入力順と一致する | pytest |
| Want | Mermaid 出力で日本語ラベル比率が主観で向上 | 5 記事の目視 |
| Want | `--image-describe` で Mermaid SKIP の画像に `> 図の要約:` が挿入される | 手動実行 |
| Want | `--image-describe` なしでは Vision 解説 API 呼び出しが走らない | pytest (API 呼び出し数) |
| 後方互換 | `bbtg-digest run [--count N] [--url URL] [--compare] [--dry-run]` が従来通り動く (出力はバンドル形式に変わる) | 手動実行 |
| 非機能 | 30 MB 超の HTML 入力がエラーメッセージ付きで拒否される | 手動実行 |
| 非機能 | `BBTG_CONCURRENCY=1` で逐次動作に戻せる | 手動実行 |
| テスト | `uv run pytest` が全パス | テスト実行 |

## 7. リスクと緩和策

| リスク | 影響 | 確率 | 緩和策 |
|---|---|---|---|
| gemini SDK レート制限 | 中 | 中 | 既定 concurrency=4 に抑え、既存リトライを活用。`BBTG_CONCURRENCY` で下方調整可能。 |
| Substack HTML 構造の将来変更 | 中 | 低 | `isolate_article_body` を多段フォールバック構成。最終的には入力 HTML 全体を本文扱い。 |
| claude-code subprocess の遅さ | 中 | 低 | 既定 concurrency=1。ユーザーには API キー設定を案内。 |
| 並列ログの可読性低下 | 低 | 中 | `[sec k/N 開始/完了 (Xs)]` の連番付きで stderr 出力。 |
| 新 `translate` で混乱 | 低 | 低 | `run` / `list` を維持しヘルプで新コマンドを案内。 |
| 巨大 HTML 入力 | 低 | 低 | 30 MB 上限。 |
| プロンプト変更による出力差 | 低 | 中 | スナップショット比較は O7 で除外、目視確認のみ。 |
| Gemini `Part.from_bytes` 大サイズ画像 | 低 | 低 | Substack 画像は実サンプルで数十 KB-数百 KB。問題化する可能性は低いが、エラー時は既存リトライで対応。 |

## 8. Out of scope

- **O1.** 画像再生成 (Gemini Image generation / DALL-E 等)
- **O2.** Google 翻訳 API (deepl / google-cloud-translate) 導入
- **O3.** RSS 以外の情報源追加
- **O4.** Web UI 化
- **O5.** Cookie / 認証による有料記事の自動取得
- **O6.** Markdown 以外の出力フォーマット
- **O7.** LLM 出力のスナップショットテスト
- **O8.** 非同期 (asyncio) 化

PLAN_READY: .omc/plans/bytebytego-digest-ux-paid-articles.md
