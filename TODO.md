# bytebytego-digest TODO

実装済み範囲の先にある未着手の改善項目を残しておく。優先順位順に並べている。

## 済: 純粋翻訳バックエンド (Google Cloud Translate v2 Basic)

2026-04-11 に実装完了。計画ファイル `.omc/plans/bytebytego-digest-google-translate.md` 参照。

### 実装したもの

- `TranslationProvider` プロトコル新設 (`src/bbtg_digest/translator/translators/base.py`)
- `GoogleTranslateV2Provider` 実装 (`src/bbtg_digest/translator/translators/google_v2.py`) — 素の HTTP 呼び出し、チャンク分割、HTML エンティティ処理
- `markdown_bridge` 新設 — Markdown ↔ HTML 往復で `<pre>`/`<code>` によるコードブロック保護
- `TranslationProcessor` の二系統化 — `client` (LLM) / `translator_provider` (純粋翻訳) を排他的に受け取る
- `Config.resolved_translator()` — `GOOGLE_TRANSLATE_API_KEY` 有無で `google-v2` / `llm` を自動判定
- `cli._build_processor()` ヘルパーで 3 箇所の Processor 組み立てを統一
- `--translator` CLI オプション (`-T google-v2` / `-T llm`)
- 139 件のユニットテスト (GCT 12 / markdown_bridge 14 / processor+translator 16 / cli 5 / config 追加 8 + 既存)
- README / CLAUDE.md / .env.example の全面更新

### 効果 (見込み、Step 9 の E2E で最終確認)

- 5 セクション記事で LLM 経路の 2-3 分 → 数秒オーダー
- 503 不安定性からの解放
- LLM の意訳ドリフト排除
- 1 記事あたりのコストが数十円 → 数円以下 (無料枠 500k chars/月に収まる)

## 1. GCT v3 (Advanced) 対応と Glossary

### 背景

現在採用している GCT v2 Basic は `Postgres` / `Kafka` / `AWS` 等の固有名詞を日本語化してしまう可能性がある (v2 は Glossary 機能が無いため)。v3 Advanced は Glossary 機能をフルサポートし、固有名詞の原文保持を保証できる。

### スコープ

- `google-cloud-translate` 公式 SDK (v3 クライアント) を依存に追加
- `translators/google_v3.py` 新設 (`TranslationServiceClient` ベース)
- GCS バケット + Glossary TSV の初回セットアップ手順を `scripts/` に用意
- 固有名詞辞書を同梱 (技術用語、クラウドサービス名、OSS 名)
- 認証は `GOOGLE_APPLICATION_CREDENTIALS` (サービスアカウント JSON) + `GOOGLE_CLOUD_PROJECT` に統一 (GCP 標準)
- `BBTG_TRANSLATOR=google-v3` で選択可能に
- v2 と v3 は併存させる

### 論点

- Glossary を最初から付けるか、後付けで段階的に入れるか
- ロケーションは `us-central1` (Glossary フル機能) 推奨
- セットアップコストが v2 より高いので、v2 でも十分なユーザー向けに v2 を残し続ける

## 2. GCT 経路の文体問題 (です・ます → だ・である)

### 背景

Google Cloud Translate はプロンプトによる文体指定を受け付けないため、GCT 経路の翻訳結果は「です・ます」調になる (2026-04-11 E2E 検証で確認)。プロジェクトの翻訳ポリシーは「だ・である」調を基本としているが、GCT 経路はこれを満たせない。LLM 経路 (Gemini 等) は SYSTEM_PROMPT で指定できるので問題ない。

### 対応候補

| 案 | 実装量 | 品質 | コスト |
|---|---|---|---|
| **A-1**: 許容 + README 注記 (現状) | ゼロ | ポリシー違反 | ゼロ |
| **A-2**: 正規表現ベースの「です・ます→だ・である」後処理 | 小 | 不完全 (「ません」「ますが」等の活用を正しく処理するのが難しい) | ゼロ |
| **A-3**: GCT 後に LLM で文体だけ整える 2 段階パイプライン | 中 | 高 | LLM 呼び出し 1 回/セクション (既存 LLM 経路の 1/N のコスト) |
| **A-4**: ルールベース形態素解析 (fugashi + 自前置換) | 中-大 | 高 | ゼロ |

### 現状

A-1 (README 注記のみ) で運用中。`bbtg-digest translate -T llm` で LLM 経路に切り替えられるので、厳密な文体が必要な時は手動で逃げられる。

## 3. GCT 経路の画像注釈生成

### 背景

GCT 経路の画像注釈は `image.caption` または `image.alt` を個別翻訳するだけなので、Substack のように両方とも空の HTML では注釈が全く生成されない。LLM 経路は周辺段落から「下の図を参照せよ」式の注釈を推測生成している。

### 対応候補

| 案 | 実装量 | 備考 |
|---|---|---|
| **B-1**: 現状許容 (既存データのみ) | ゼロ | Substack では画像注釈ゼロ |
| **B-2**: Step 6 (Vision 画像解説) の実装で補完 | 大 | 別項目、計画あり |
| **B-3**: GCT 経路でも「画像の直前段落の最終文」を注釈として流用 | 小 | 簡易だが LLM の推測生成には劣る |

### 現状

B-1 (現状許容) で運用中。Step 6 (Vision) が実装されれば自動的に補完される。

## 4. その他の翻訳バックエンド追加

`TranslationProvider` プロトコルはバックエンド追加を前提に設計してある。以下の候補から必要に応じて追加する:

| 候補 | 長所 | 短所 |
|------|------|------|
| **DeepL API** | 技術文書に強い、無料枠 500k chars/月、高品質、deterministic | 英→日の用語選択が硬い、固有名詞の扱いに癖あり |
| **Helsinki-NLP/opus-mt** (ローカル) | 完全オフライン、コストゼロ、deterministic | 品質は API より劣る、PyTorch 依存で重い |
| **Argos Translate** (ローカル) | 軽量ローカル、無料 | 品質は中程度 |

GCT v2 で運用してみて不足を感じたら検討する。

## 5. Step 6: Vision 画像解説 opt-in

計画ファイル `.omc/plans/bytebytego-digest-ux-paid-articles.md` の Step 6 として残っている。

- `--image-describe` フラグで有効化 (既に CLI オプションとしては受付済み、実処理が未実装)
- Mermaid 化に SKIP された画像 (写真・スクリーンショット等) に対し、Vision で 2-3 行の日本語説明を生成
- `image.ja_description` フィールドを使って Markdown に `> 図の要約: ...` として併記
- GCT 経路 + Vision で課題 3 (画像注釈) も同時に解決する狙い

## 6. Step 8: テスト・ツール整備

- `pyproject.toml` の `[tool.uv]` セクションは既に pytest 用の設定を持つが、`dependency-groups.dev` への移行 (uv が deprecation 警告を出している)
- `tests/conftest.py` で共通フィクスチャ整備 (Spotify サンプル path など)
- `ruff` / `mypy` 設定
- 可能ならベンチマーク (速度計測用) のスクリプトを `scripts/` に追加

## 7. 運用系の細かい改善

- **再実行時のキャッシュ**: 同じ記事を翻訳するとき、すでにあるバンドルがあれば skip するオプション `--skip-existing`
- **失敗セクションのリトライ**: 部分失敗した bundle に対し、失敗セクションだけ再翻訳する `--retry-failed <bundle-dir>` モード
- **バッチ処理**: `bbtg-digest batch <dir>/*.html` で複数ファイルを一度に処理
- **公開先アップロード**: 現状 Out of scope (O9) だが、将来 GitHub / GCS / Notion へのバンドルアップロード機能
- **モデル指定の整備**: `gemini-2.5-flash` がデフォルトだが、`gemini-2.5-pro` のほうが失敗率が低い場合がある。`--model gemini-2.5-pro` で逃げられるよう `.env.example` にコメント追加 (LLM 経路のみ有効)

## 8. 画像の扱い改善

- 現状、画像は原画像を埋め込むだけ。LLM Vision でキャプション生成 (Step 6 と関連) を付けるとより充実する
- 画像のリサイズ・圧縮: 元画像が 3MB を超えると LLM Vision がタイムアウトすることがある。出力前に横幅 1600px 以下に縮小するオプション

## 参考

- 計画ファイル:
  - `.omc/plans/bytebytego-digest-ux-paid-articles.md` (rev 3) — UX / 有料記事対応
  - `.omc/plans/bytebytego-digest-google-translate.md` — GCT v2 統合
- 実装済みコミット範囲:
  - Step 0-5 (Gemini バグ修正 / プロバイダー自動判定 / extractor / 出力バンドル / translate コマンド / 並列化 / プロンプト強化)
  - 翻訳モード化リファクタ
  - GCT v2 統合 (2026-04-11)
