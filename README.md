# 不動産トレンド収集（X → Claude → 毎朝レポート）

毎朝、前日にX（旧Twitter）で投稿された不動産関連の投稿を集めます。Claudeが要点をまとめ、GitHubのIssueとして届けます。

## 仕組み

1. **収集**（`src/collect.py`）：`config/keywords.yml` のキーワードでX APIを検索し、前日分を `data/日付.json` に保存します。
2. **集計と分析**（`src/report.py`）：キーワードごとの件数を過去7日の平均と比べ、「急増」や「新しく出現」に印を付けます。そのうえで、Claudeが要点・話題・投資家の関心・融資の空気感・自社への示唆をまとめます。
3. **配信**：「不動産トレンド 2026-12-07」のような題名のIssueで届きます。GitHubアプリの通知を入れておけばスマホでも読めます。

## 初回の設定（約15分）

### 1. X APIのトークンを取る
1. https://developer.x.com にログインし、開発者アカウントを作ります。
2. Developer Console でプロジェクトとアプリを作り、**Bearer Token** をコピーします。
3. クレジットを購入します（まずは少額で十分です）。使いすぎ防止のため、支払い上限（spending limit）も設定しておくと安心です。

### 2. ClaudeのAPIキーを取る
https://console.anthropic.com で **API Key** を発行し、コピーします。

### 3. GitHubにリポジトリを作る
1. GitHubで新しいリポジトリを作ります。名前の例は `fudosan-trend` です。外部に見せないなら **Private** にしてください。
2. このフォルダの中身をすべてアップロードします。`.github` フォルダも忘れずに入れてください。
3. リポジトリの **Settings → Secrets and variables → Actions → New repository secret** で、次の2つを登録します。
   - `X_BEARER_TOKEN`：手順1のトークン
   - `ANTHROPIC_API_KEY`：手順2のキー
4. **Settings → Actions → General → Workflow permissions** で「Read and write permissions」を選びます。

### 4. 試しに動かす
**Actions タブ → 不動産トレンド（毎朝） → Run workflow** を押します。数分で Issue にレポートが届けば完了です。以後は毎朝6:47（日本時間）に自動で動きます。

## よくある調整

| やりたいこと | 変更する場所 |
|---|---|
| キーワードを足す・消す | `config/keywords.yml` の `words` |
| 費用を抑える | `config/keywords.yml` の `max_posts` を減らす |
| 届く時刻を変える | `.github/workflows/daily.yml` の `cron`（UTCで書く。日本時間から9時間引く） |
| まとめ方を変える | `src/report.py` の `prompt` の見出し |
| Claudeのモデルを変える | Secretsに `CLAUDE_MODEL` を追加し、workflowの env にも追加する |

## 費用の目安

- X API：投稿1件の読み取りが約0.005ドルです。初期設定は4グループ×最大100件＝1日最大400件で、月に最大約60ドル（約9,000円）です。
- X API の件数カウント（counts）：キーワード1つにつき1日1回、合計約20回呼びます。料金は契約プランの表示で確認してください。
- Claude API：1日1回の分析なので、月に数百円程度です。
- GitHub Actions：Privateリポジトリでも無料枠に収まります。

## 注意

- キーワードごとの件数は、X全体の投稿数を数える機能（counts）で取ります。本文を読む上限（max_posts）には左右されません。
- counts が使えない契約や失敗した日は、取得した投稿の中で数えた件数に切り替わり、レポートの表に「⚠️X全体ではない」と出ます。数え方が違う日どうしは比べません。
- 最初の1週間は比較する過去データが少ないため、「急増」の判定は参考程度にしてください。
