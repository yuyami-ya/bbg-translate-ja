# bytebytego-digest: Google Cloud Translate 統合プラン

作成日: 2026-04-11
前提: TODO.md の 1 番「純粋翻訳バックエンド追加」を、Google Cloud Translation v2 (Basic) で実装する。

## 目的

LLM (Gemini / Claude / OpenAI) によるセクション翻訳を Google Cloud Translate v2 に置き換え、以下を達成する。

- **安定性**: Gemini 無料枠の `503 UNAVAILABLE` から脱却する。
- **忠実性**: LLM の意訳ドリフトを排除し、原文に近い訳を得る。
- **速度**: 5 セクション記事で数分 → 数秒オーダーに短縮する。
- **コスト**: 1 記事数十円 → 数円以下 (GCT v2 は $20 / 1M chars)。
- **LLM 非依存**: Mermaid 機能は既に廃止済みなので、画像解説 (Step 6) 未使用なら LLM を完全に外せる。

## スコープ

### 対象

- `TranslationProvider` プロトコル新設 (既存 `LLMProvider` と並存)
- Google Cloud Translate v2 Basic クライアント実装 (API キー 1 本で動く)
- `TranslationProcessor` の二系統化 (translator 軸と llm 軸の分離)
- `Config` / CLI / `.env.example` の追加
- Markdown → HTML → GCT → Markdown の往復処理
- 画像注釈を `alt` / `caption` の個別翻訳に置き換え
- テスト (ユニット + モック GCT)

### 対象外 (別 TODO)

- GCT v3 (Advanced) 対応、Glossary 機能
- DeepL / opus-mt / Argos Translate 等の他バックエンド (プロトコルだけ共通化しておく)
- Step 6 (Vision 画像解説)
- `--skip-existing` / `--retry-failed` / `batch` 等の運用系機能

## 設計決定 (ユーザー承認済み)

| 分岐点 | 決定 |
|--------|------|
| A. GCT バージョン | **v2 (Basic)**、API キー 1 本で動く |
| B. Markdown の扱い | **B-1: Markdown → HTML → GCT (`format=html`) → Markdown** |
| C. 画像注釈 | **C-2: `alt`/`caption` を個別 GCT 翻訳** |
| D. Provider 抽象 | **D-2: translator 軸と llm 軸を分離、LLM 系もフォールバックとして残す** |
| E. 環境変数名 | **E-1: `GOOGLE_TRANSLATE_API_KEY`** (Gemini 用 `GOOGLE_API_KEY` とは別) |

## アーキテクチャ

### 現状 (Before)

```
CLI (translate コマンド)
  ↓
Config (provider: gemini|openai|claude|claude-code)
  ↓
create_provider(provider_name) → LLMProvider
  ↓
TranslatorClient(LLMProvider)
  ↓
TranslationProcessor
  ├─ _translate_title(): TITLE_PROMPT → client.translate()
  └─ _translate_section(): SECTION_PROMPT_* → client.translate()
                          → "### 見出し / ### 本文 / ### 画像注釈" を正規表現パース
```

### 変更後 (After)

```
CLI (translate コマンド)
  │   --translator google|llm  (既定: google)
  │   --provider  gemini|...   (LLM フォールバック用)
  ↓
Config
  ├─ translator: str  (google|llm)
  └─ provider:   str  (LLM 系、translator=llm の時だけ使う)
  ↓
create_translator(translator_name) → TranslationProvider  ← 新設
create_provider(provider_name)     → LLMProvider          ← 既存
  ↓
TranslationProcessor
  ├─ translator_provider: TranslationProvider | None
  ├─ llm_provider:        LLMProvider | None
  │
  ├─ _translate_title():
  │     if translator_provider: translator.translate_text(title)
  │     else:                   llm_client.translate(SYSTEM, TITLE_PROMPT)
  │
  └─ _translate_section():
        if translator_provider:
            heading_ja  = translator.translate_text(heading)
            content_ja  = _translate_markdown_via_html(content)
            annotations = [translator.translate_text(img.alt or img.caption) for ...]
        else:
            (既存の LLM 系パスをそのまま呼ぶ)
```

### 新設モジュール

```
src/bbtg_digest/translator/translators/
  __init__.py
  base.py           # TranslationProvider Protocol
  google_v2.py      # GoogleTranslateV2Provider 実装
src/bbtg_digest/translator/markdown_bridge.py
                    # Markdown ↔ HTML 往復処理 (GCT 用)
```

新規依存:
- `requests` (v2 は純粋な HTTP JSON API、素の HTTP 呼び出しで実装する。google-cloud-translate の v2 Python クライアントもあるが依存が重いので避ける)
- `markdown` (CommonMark → HTML)
- `markdownify` (HTML → Markdown)

## 実装ステップ

### Step A: スケルトン追加 (依存のみ、動作変化なし)

1. `pyproject.toml` に `requests`, `markdown`, `markdownify` を追加
2. `uv lock && uv sync` で解決確認
3. **検証**: `uv run python -c "import requests, markdown, markdownify"`

### Step B: TranslationProvider Protocol と Google v2 実装

1. `src/bbtg_digest/translator/translators/base.py` を作成
   ```python
   class TranslationProvider(Protocol):
       @property
       def name(self) -> str: ...
       def translate_text(
           self,
           text: str,
           *,
           source_lang: str = "en",
           target_lang: str = "ja",
           format: Literal["text", "html"] = "text",
       ) -> str: ...
       def translate_batch(
           self,
           texts: list[str],
           *,
           source_lang: str = "en",
           target_lang: str = "ja",
           format: Literal["text", "html"] = "text",
       ) -> list[str]: ...
   ```
2. `src/bbtg_digest/translator/translators/google_v2.py` を作成
   - `POST https://translation.googleapis.com/language/translate/v2?key={API_KEY}`
   - Body: `{"q": [...], "source": "en", "target": "ja", "format": "text"|"html"}`
   - Response: `data.translations[].translatedText`
   - HTML format の場合 `&#39;` 等のエンティティが返るので `html.unescape()` で戻す
   - `requests.post()` でタイムアウト 30 秒
   - エラーハンドリング: 4xx/5xx を `TranslationError` として送出
   - バッチ: 1 回の API 呼び出しに最大 128 テキスト・合計 30,000 バイトの制約があるので、テキスト数とバイト数でチャンクする
3. **検証**: `pytest tests/translator/translators/test_google_v2.py` で `requests` をモックした単体テストを通す

### Step C: Markdown ↔ HTML 橋渡し

1. `src/bbtg_digest/translator/markdown_bridge.py` を作成
   - `markdown_to_html(md: str) -> str`:
     - `markdown.markdown(md, extensions=["fenced_code", "tables", "sane_lists"])`
   - `html_to_markdown(html: str) -> str`:
     - `markdownify.markdownify(html, heading_style="ATX", bullets="-", code_language="")`
2. 動作確認: コードブロック (``` で囲まれた block) が往復しても壊れないこと、リストのネストが維持されること
3. **検証**: `tests/translator/test_markdown_bridge.py` でラウンドトリップテストを通す

### Step D: TranslationProcessor の二系統化

1. `TranslationProcessor.__init__` に `translator_provider: TranslationProvider | None = None` を追加
2. 既存の `client: TranslatorClient` は `llm_client` にリネーム (後方互換の alias も残す)
3. `_translate_title()` 内で分岐:
   ```python
   if self._translator_provider:
       return self._translator_provider.translate_text(title)
   # 既存 LLM パス
   ```
4. `_translate_section()` 内で分岐:
   - translator_provider 使用時:
     - `heading_ja = translator.translate_text(heading)`
     - `content_ja = markdown_translate(content)` (後述)
     - `image_annotations = [translator.translate_text(img.alt or img.caption or "") for img in section.images if img.alt or img.caption]`
     - `### 見出し / 本文 / 画像注釈` のパース処理は **呼ばない** (GCT 用パスでは無用)
   - LLM パス: 既存コードそのまま
5. 新しい private method `_translate_markdown_via_html(md: str) -> str`:
   ```python
   html = markdown_to_html(md)
   translated_html = self._translator_provider.translate_text(html, format="html")
   return html_to_markdown(translated_html)
   ```
6. `PROVIDER_CONCURRENCY_DEFAULTS` に `"google-v2": 8` を追加 (GCT はレート制限が緩く並列化しやすい)
7. **検証**: `tests/translator/test_processor_with_google.py` で擬似 TranslationProvider を注入した処理が通ること

### Step E: Config と CLI 統合

1. `Config` に以下を追加:
   ```python
   translator: str = ""   # "google-v2" / "llm"
   ```
2. `Config.from_env()`:
   - `BBTG_TRANSLATOR` を読む
   - 未指定なら `resolved_translator()` で自動判定:
     - `GOOGLE_TRANSLATE_API_KEY` があれば `"google-v2"`
     - 無ければ `"llm"` にフォールバック
3. `Config.resolved_provider()` は **llm モード時だけ呼ぶ** ように CLI 側で制御
4. `src/bbtg_digest/translator/translators/__init__.py` に `create_translator(name: str) -> TranslationProvider` ファクトリを追加
5. `cli.py` の `translate` コマンドに以下を追加:
   ```python
   @click.option("--translator", default=None,
                 help="使用する翻訳バックエンド (google-v2 / llm)")
   ```
6. `translate()` 関数内:
   ```python
   translator_name = translator or config.translator
   if translator_name == "google-v2":
       translator_provider = create_translator("google-v2")
       processor = TranslationProcessor(
           llm_client=None,  # LLM は使わない
           translator_provider=translator_provider,
           max_workers=config.concurrency,
       )
   else:
       # 既存の LLM パス
   ```
7. **検証**: `bbtg-digest translate --dry-run https://...` が両系統で通る

### Step F: ドキュメント更新

1. `.env.example` に以下を追加:
   ```
   # 純粋翻訳バックエンド (推奨)
   GOOGLE_TRANSLATE_API_KEY=your-gct-api-key
   BBTG_TRANSLATOR=google-v2

   # LLM フォールバック (Vision や旧来の LLM 翻訳用)
   # GOOGLE_API_KEY=...     # Gemini
   # ANTHROPIC_API_KEY=...  # Claude
   ```
2. `README.md`:
   - 「推奨構成: Google Cloud Translate v2」セクションを追加
   - API キー取得手順 (GCP Console → API と サービス → Cloud Translation API 有効化 → API キー作成)
   - コスト目安 ($20 / 1M chars、無料枠は毎月 500k chars)
3. `CLAUDE.md`:
   - 「技術スタック」に GCT を追加
   - 「プロバイダー自動判定」の優先順位を更新
4. `TODO.md`:
   - 1 番を「済」に変更、DeepL / opus-mt は別項目として残す
   - 運用系改善の「プロバイダー切替の優先度」を更新済みに変更

### Step G: E2E 検証

1. 既存の有料記事サンプル (`tmp/paid-sample-spotify.html`) で新旧両系統を実行し、出力を比較
   - `BBTG_TRANSLATOR=llm uv run bbtg-digest translate tmp/paid-sample-spotify.html -o /tmp/out-llm`
   - `BBTG_TRANSLATOR=google-v2 uv run bbtg-digest translate tmp/paid-sample-spotify.html -o /tmp/out-google`
2. 以下を確認:
   - 両バンドルが生成される
   - 処理時間: google 版 << llm 版
   - コードブロックが崩れていない
   - 固有名詞 (Postgres, Kafka 等) が原文のまま残る傾向を確認 (v2 は Glossary なしなので部分的には訳される可能性あり、度合いを見る)
   - 画像 annotations が alt/caption の訳で埋まっている
3. 失敗 (ネット/レート制限) 時に既存の「英語原文プレースホルダー」フォールバックが動くこと

## 受け入れ条件

- [ ] `GOOGLE_TRANSLATE_API_KEY` 1 本の設定だけで `bbtg-digest translate` が動く
- [ ] GCT v2 パスでセクション翻訳に Markdown 崩れが発生しない (特にコードブロック)
- [ ] LLM パスが既存同等に動き続ける (後方互換性)
- [ ] ユニットテストで GCT クライアント・Markdown 橋渡し・Processor 分岐を網羅
- [ ] 5 セクション記事で GCT 版が LLM 版より明確に高速 (目安: 10 倍以上)
- [ ] `pytest` が全て通る

## リスクと対策

| リスク | 対策 |
|--------|------|
| Markdown ↔ HTML 往復でフォーマット崩れ | ラウンドトリップテストを複数のサンプル (コードブロック、ネストリスト、テーブル、引用) で用意。崩れたら `markdown_bridge.py` 内で調整 |
| GCT 無料枠超過 (500k chars/月) | README に明記、使用量メトリクスは Google Cloud Console で確認する旨を記載 |
| 固有名詞が訳されてしまう | v2 は Glossary 非対応。`translator=llm` にフォールバック可能にして逃げ道を残す。将来 v3 対応で Glossary 導入 |
| 既存の LLM 経路にリグレッション | LLM 経路のテストを維持、`translator=llm` 指定で既存動作と同じになることを E2E で確認 |
| `html.unescape` で多重エスケープに遭遇 | ユニットテストで `&amp;amp;` 的なケースを検証、問題あれば `format=text` に落とす退避経路を用意 |

## ロールバック戦略

- Step A-F は機能追加のみでフラグ制御 (`BBTG_TRANSLATOR`) なので、環境変数を外せば既存 LLM 動作に戻る
- Step G で問題が見つかったら `BBTG_TRANSLATOR=llm` を既定にしたまま、GCT は opt-in 機能として残す

## 参考

- [Cloud Translation v2 Basic REST](https://cloud.google.com/translate/docs/reference/rest/v2/translate)
- [料金](https://cloud.google.com/translate/pricing) — v2 Basic: $20 / 1M chars、毎月 500k chars 無料
- TODO.md 1 番
