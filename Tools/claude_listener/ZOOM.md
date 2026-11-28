# Zoom ミーティングに Claude を参加させる

Claude を Zoom の参加者の1人（名前「Claude」）として会議に入れ、会議の会話を聞かせて、呼ばれたら声で発言させる手順です。Mac と Windows のどちらでも、最後に実行するコマンドは同じ `python listener.py --zoom` です。

## しくみ

PC の中に「仮想の音声ケーブル」を2本作り、Claude 用の Zoom とこのシステムをつなぎます。

```
            ケーブル①（会議の音声）
Claude用Zoom のスピーカー ─────────▶ listener.py が聞く
Claude用Zoom のマイク   ◀───────── listener.py が話す
            ケーブル②（Claude の声）
```

| | ケーブル①（会議の音声） | ケーブル②（Claude の声） |
|---|---|---|
| **Mac** | BlackHole 2ch | BlackHole 16ch |
| **Windows** | VB-CABLE（CABLE Input / CABLE Output） | VB-CABLE A+B の A（CABLE-A Input / CABLE-A Output） |

## 1. 仮想ケーブルを入れる（最初の1回だけ）

### Mac

[Homebrew](https://brew.sh/) が入っていれば：

```bash
brew install blackhole-2ch blackhole-16ch
```

Homebrew がない場合は、[BlackHole の公式サイト](https://existential.audio/blackhole/) から 2ch 版と 16ch 版の両方をダウンロードしてインストールします（無料）。インストール後、Mac を再起動してください。

### Windows

[VB-Audio の公式サイト](https://vb-audio.com/Cable/) から次の2つをダウンロードし、それぞれ zip を展開して `VBCABLE_Setup_x64.exe` を**右クリック →「管理者として実行」**でインストールします。

1. **VB-CABLE Driver**（無料）
2. **VB-CABLE A+B**（寄付制。無料でダウンロードできます）

インストール後、Windows を再起動してください。

### 確認

```bash
python listener.py --list-devices
```

一覧に Mac なら `BlackHole 2ch` と `BlackHole 16ch`、Windows なら `CABLE Output` と `CABLE-A Input` が出ていれば OK です。

## 2. Claude 用の Zoom で会議に入る

自分が同じ PC の Zoom アプリで参加する場合、**Claude はブラウザ版 Zoom で参加させる**のが簡単です（スマホや別の PC で自分が参加するなら、Claude 側は Zoom アプリでも構いません）。

1. ブラウザで `https://zoom.us/wc/join/<ミーティングID>` を開き、名前を「Claude」にして参加
2. 会議画面のオーディオ設定で次のように選ぶ

| Claude 用 Zoom の設定 | Mac | Windows |
|---|---|---|
| **スピーカー** | BlackHole 2ch | CABLE Input |
| **マイク** | BlackHole 16ch | CABLE-A Output |

3. マイクのミュートを解除しておく
4. （おすすめ）Zoom の設定で「背景雑音を抑制」を「低」にする。合成音声が雑音として消されにくくなります

## 3. Claude を起動する

```bash
python listener.py --zoom
```

起動時に `入力デバイス: BlackHole 2ch`（Windows では `CABLE Output`）、`出力デバイス: BlackHole 16ch`（Windows では `CABLE-A Input`）と表示されれば接続できています。会議で誰かが「クロード、〜」と呼ぶと、Claude が会議に向かって話します。

続けて話しかけたい場合は、Claude の発言後しばらくは名前なしでも答えるようにできます：

```bash
python listener.py --zoom --followup-sec 10
```

## うまくいかないとき

| 症状 | 確認すること |
|---|---|
| 「デバイスが見つかりません」と出て終了する | 仮想ケーブルが入っているか（`--list-devices`）。インストール後に再起動したか |
| 会議の声が文字起こしされない | Claude 用 Zoom の**スピーカー**が BlackHole 2ch / CABLE Input になっているか。`--threshold 0.003` のように音量しきい値を下げる |
| Claude の声が会議に届かない | Claude 用 Zoom の**マイク**が BlackHole 16ch / CABLE-A Output か、ミュートになっていないか |
| 声が途切れる | Zoom の「背景雑音を抑制」を「低」にする |
| デバイス名が違う | `--device "名前の一部"` と `--output-device "名前の一部"` で直接指定できる（`--zoom` より優先） |

## 注意

- 会議の音声はまとめて1本で入ってくるので、誰が話したかは区別されません（Claude は文脈から判断します）。
- 会議の内容を Claude に聞かせることになるので、参加者には事前に一言伝えておきましょう。
