# LINE秘書（LINEグループ ⇄ 秘書）

LINEグループで社長が「秘書、〇〇して」と送ると、秘書（Claude）が返事をする受信サーバーです。
Vercel に置いて動かします。

```
LINEグループ → LINE Platform → (Webhook) → Vercel: /api/webhook → Claude → LINE に返信
```

## 何に答えるか

| 場面 | 答える条件 |
|---|---|
| 1対1のトーク | すべてのテキスト |
| グループ | 公式アカウントへの**メンション**、または**「秘書」で始まる**メッセージだけ（雑談には反応しない） |
| グループに招待されたとき | あいさつを返す |

- LINEから送られてきたことを `X-Line-Signature`（チャネルシークレットによる署名）で必ず確かめ、合わないものは捨てます。
- 1回ごとに独立した会話です（前のやりとりは覚えていません）。
- このLINEからリポジトリのファイルやチケットは**操作しません**。秘書はタスク案を返すだけです。

## ファイル

| ファイル | 役割 |
|---|---|
| `api/webhook.py` | Vercel の関数（Webhook URL の入り口） |
| `api/_secretary.py` | 署名確認・返事するかの判定・Claude への問い合わせ・LINEへの返信。秘書の人柄（システムプロンプト）もここ |
| `vercel.json` | 関数の最大実行時間（60秒） |
| `tests/test_secretary.py` | テスト（課金・通信なし） |

## セットアップ手順

### 1. LINE側（画像の手順1・2・5）
1. [LINE Official Account Manager](https://manager.line.biz) で公式アカウントを作る
2. [LINE Developers](https://developers.line.biz/console/) で Messaging API を有効にし、チャネルを開く
3. 「チャネル基本設定」で**チャネルシークレット**、「Messaging API設定」で**チャネルアクセストークン（長期）**を発行
4. 「Messaging API設定」で「グループトーク・複数人トークへの参加を許可する」をオン
5. LINE Official Account Manager の応答設定で「応答メッセージ」をオフ、「Webhook」をオン（自動の定型文が二重に出ないように）

### 2. Vercel に置く
1. Vercel で新しいプロジェクトを作り、このリポジトリを選ぶ
2. **Root Directory** を `integrations/line_secretary` にする
3. **Environment Variables** に次を登録する（値はチャットやファイルに貼らず、Vercelの画面にだけ入れる）

| 変数名 | 必須 | 中身 |
|---|---|---|
| `LINE_CHANNEL_SECRET` | ✅ | チャネルシークレット |
| `LINE_CHANNEL_ACCESS_TOKEN` | ✅ | チャネルアクセストークン（長期） |
| `ANTHROPIC_API_KEY` | ✅ | Claude の APIキー（[Claude Console](https://platform.claude.com/) で発行） |
| `ALLOWED_SOURCE_IDS` | 推奨 | 答えてよいグループID（`C…`）・ユーザーID（`U…`）をカンマ区切り。空なら誰にでも答える |
| `CLAUDE_MODEL` | 任意 | 既定 `claude-opus-5-6` |
| `CLAUDE_EFFORT` | 任意 | `low` / `medium`（既定）/ `high`。低いほど速く安い |
| `BOT_TRIGGER_WORDS` | 任意 | 呼びかけ語をカンマ区切り。既定 `秘書,@秘書,＠秘書` |

4. デプロイする。`https://<プロジェクト>.vercel.app/api/webhook` をブラウザで開いて
   `LINE secretary webhook is running` と出ればOK

### 3. Webhook を登録（画像の手順4）
1. LINE Developers の「Messaging API設定」→ Webhook URL に `https://<プロジェクト>.vercel.app/api/webhook`
2. 「Webhookの利用」をオン → 「検証」を押して「成功」と出ればつながっています

### 4. グループに招待（画像の手順6）
1. 公式アカウントを友だち追加し、グループに招待する → あいさつが届く
2. 「秘書、今週の動画企画を3つ考えて」と送って返事が来るか確かめる

### 5. 自分たちのグループだけに絞る（推奨）
知らない人がこの公式アカウントをグループに招待すると、そこでもClaudeが動いて料金がかかります。
グループに招待した後、Vercel の **Logs** に `[line] joined: C…` と出るので、その `C…` を
`ALLOWED_SOURCE_IDS` に入れて再デプロイしてください。

## 料金の目安
- LINE: 返信（reply）は無料です。
- Claude: 1往復ごとに API の料金がかかります。安くしたいときは `CLAUDE_EFFORT=low` にします。
- 断られた（refusal）ときは、API 側で別のモデルに自動で切り替える設定（fallbacks）を入れています。

## テスト

```bash
pip install -r requirements.txt
```

```bash
python3 -m unittest discover -s tests
```
