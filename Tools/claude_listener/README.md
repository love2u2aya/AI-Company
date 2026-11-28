# Claude Listener — 常時リスニング型 Claude 会話システム

部屋の会話をずっと聞いていて、**「クロード」と呼ばれたら話の流れを読んで声で発言する**システムです。

```
マイク ─▶ 発話区切り(VAD) ─▶ 文字起こし(faster-whisper, ローカル) ─▶ 会話ログ(直近10分)
                                                                 │
                                         「クロード」を検出 ──────┘
                                                 ▼
                         Claude API（会話ログ全体＋呼びかけ）─▶ 文ごとに即読み上げ
```

## 特徴

- **常時聞き取り**：文字起こしは手元のPCで実行（音声は外部に送られません）。Claude に送るのは呼ばれたときの会話ログ（テキスト）だけです。
- **文脈を読む**：呼ばれた瞬間の一言だけでなく、直近の会話全体（既定10分）を渡すので「それってどうなの？」のような指示語にも対応します。
- **すぐ話し始める**：応答をストリーミングで受け取り、1文できるごとに読み上げます。
- **名前だけ呼んでもOK**：「クロード」→「はい。」→ 次の発言を用件として受け付けます（6秒以内）。
- **自分の声を拾わない**：Claude が考え中・話している間はマイク入力を無視します。

## かんたん起動（おすすめ）

### 初回だけ

1. [Python 3.12](https://www.python.org/downloads/) を入れる（Windows はインストール画面で「Add python.exe to PATH」にチェック）
2. このプロジェクトを PC に取り込む（`git clone` または GitHub の「Download ZIP」）
3. API キーを PC に保存する（[Claude Console](https://platform.claude.com/) で発行。Claude.ai の Pro / Max 契約とは別の従量課金）

Windows（PowerShell で1回実行し、開き直す）：

```bash
setx ANTHROPIC_API_KEY "sk-ant-..."
```

Mac（ターミナルで1回実行し、開き直す）：

```bash
echo 'export ANTHROPIC_API_KEY="sk-ant-..."' >> ~/.zshrc
```

### 毎回

1. （使うなら）VOICEVOX を起動
2. （Zoom のときだけ）Claude 用 Zoom で会議に入る（[ZOOM.md](ZOOM.md) の手順2）
3. `Tools/claude_listener` フォルダの起動ファイルをダブルクリック

| | 家で使う | Zoom で使う |
|---|---|---|
| Windows | `Claude起動.bat` | `Claude起動（Zoom）.bat` |
| Mac | `Claude起動.command` | `Claude起動（Zoom）.command` |

初回は Python 環境とライブラリを自動で準備します（数分）。`git pull` で更新してライブラリが増えたときも自動で入れ直します。終了はウィンドウで `Ctrl + C`。

- 声や速さを固定したいときは、起動ファイルをメモ帳などで開き `EXTRA_ARGS=` の後ろにオプションを書きます（例：`--voice 8 --speed 1.2`）。
- Mac で「開発元を確認できないため開けません」と出たら、ファイルを右クリック →「開く」を選んでください（ZIP で取り込んだ場合に出ることがあります）。

## 手動セットアップ（コマンドで動かす場合）

```bash
cd Tools/claude_listener
```

```bash
python3 -m venv .venv && source .venv/bin/activate
```

（Windows では `py -m venv .venv` → `.venv\Scripts\activate`）

```bash
pip install -r requirements.txt
```

### 読み上げの声

**おすすめは [VOICEVOX](https://voicevox.hiroshiba.jp/)**（無料・Mac / Windows 対応・PC 内で動作）。アプリを起動しておくだけで自動的に使われ、OS 標準より格段に自然な声になります。

```bash
python listener.py --list-voices
```

で声の一覧と番号を確認し、`--voice 8` のように選べます（既定は 3 = ずんだもん）。`--speed 1.2` で少し速く話します。VOICEVOX 互換の [AivisSpeech](https://aivis-project.com/) なら `--voicevox-url http://127.0.0.1:10101` を付けてください。

VOICEVOX が起動していないときは OS 標準の声を使います：macOS は `say`（Kyoko）、Linux は `espeak-ng`、Windows は標準音声（日本語の声を自動で選びます）。

> VOICEVOX の声は家庭内・会議内で使うぶんには問題ありませんが、**録音して動画などで公開する場合はキャラクターごとの利用規約に従ってクレジット表記**（例:「VOICEVOX:ずんだもん」）が必要です。

Claude API の利用には [Claude Console](https://platform.claude.com/) で発行する API キーが必要です（Claude.ai の Pro / Max 契約とは別の従量課金）。

## 使い方

マイクで常時リスニング：

```bash
python listener.py
```

マイクなしで動作確認（キーボードで会話を入力、`名前: 発言` で話者指定可）：

```bash
python listener.py --text
```

Zoom ミーティングに参加者として入れる（Mac / Windows 共通。手順は [ZOOM.md](ZOOM.md)）：

```bash
python listener.py --zoom
```

API を呼ばずに、Claude に送られるプロンプトだけ確認：

```bash
python listener.py --text --dry-run --tts none
```

### よく使うオプション

| オプション | 説明 | 既定 |
|---|---|---|
| `--wake` | 呼びかけ語（カンマ区切り） | `クロード,くろーど,くろうど,クロウド,claude` |
| `--context-min` | Claude に渡す会話ログの長さ（分） | 10 |
| `--followup-sec` | Claude の発言後、名前なしで続けて話しかけられる秒数 | 0（無効） |
| `--effort` | 思考の深さ。テンポ重視は `low`、じっくり考えさせるなら `medium`/`high` | low |
| `--model` | 使用モデル | `claude-opus-5-5` |
| `--whisper-model` | 文字起こし精度（`base` 速い ↔ `medium`/`large-v3` 高精度） | small |
| `--device` / `--list-devices` | マイクの選択（番号 or 名前の一部） | 既定デバイス |
| `--output-device` | Claude の声を流すスピーカー（番号 or 名前の一部） | 既定スピーカー |
| `--zoom` | Zoom 連携。仮想オーディオを自動選択（[ZOOM.md](ZOOM.md)） | オフ |
| `--threshold` | 音量しきい値（反応しすぎ／しなさすぎの調整） | 自動 |
| `--silence-ms` | 何ミリ秒黙ったら発話の区切りとみなすか | 700 |
| `--voice` / `--list-voices` | 声の選択（VOICEVOX はキャラクター番号） | ずんだもん |
| `--speed` | 読み上げ速度（VOICEVOX のみ） | 1.0 |
| `--log FILE` | 会話ログをファイルに追記保存 | なし |

### 補足

- Claude が応答を拒否した場合に備え、サーバー側フォールバック（別モデルで自動再試行）を有効にしています。不要なら `--no-fallbacks`。
- 呼ばれていない間は API を一切呼ばないので、料金がかかるのは呼びかけたときだけです。
- 「クラウド」は誤反応を避けるため呼びかけ語に含めていません。

## テスト

```bash
python -m unittest test_core -v
```

## ファイル構成

- `listener.py` — マイク入力・文字起こし・読み上げ・Claude 呼び出し（エントリポイント）
- `core.py` — 会話ログ、呼びかけ検出、プロンプト、文区切り（音声ライブラリ非依存）
- `test_core.py` — `core.py` のテスト
- `ZOOM.md` — Zoom ミーティングに参加させる手順（Mac / Windows）
- `Claude起動*.bat` / `Claude起動*.command` — ダブルクリック用の起動ファイル（Windows / Mac）
- `scripts/` — 起動ファイルの中身（環境の自動準備）
