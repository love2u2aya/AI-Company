"""会話リスナーの中核ロジック（音声ライブラリに依存しない部分）。

- 会話ログ（直近N分）の保持
- 呼びかけ（ウェイクワード）検出
- Claude に渡すプロンプトの組み立て
- ストリーミング応答を「読み上げ単位（文）」に区切る処理
"""
from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass, field

DEFAULT_WAKE_WORDS = ["クロード", "くろーど", "くろうど", "クロウド", "claude"]

SYSTEM_PROMPT = """\
あなたは「Claude（クロード）」です。部屋に置かれたマイクを通して、人間同士の会話を横でずっと聞いています。
誰かがあなたの名前を呼んだときだけ発言します。今まさに呼ばれました。

発言のルール:
- 会話ログ全体から話の流れ・話題・誰が何に困っているかを読み取り、呼びかけに対して最も適切な一言を返す。
- 返答はそのまま音声で読み上げられる。話し言葉の自然な日本語で、基本は1〜3文。詳しく頼まれたときだけ長くする。
- マークダウン、箇条書き、記号、URL、絵文字は使わない。数字は読みやすく。
- 会話ログは音声認識の結果なので誤字・聞き間違いがある。文脈から意味を補って解釈する。
- 呼びかけの意図が本当に分からないときは、短く聞き返す。
- 会話ログに「Claude:」とあるのは、過去にあなた自身が話した内容。
"""


@dataclass
class Utterance:
    t: float
    speaker: str
    text: str


@dataclass
class Transcript:
    """直近 window_sec 秒の発話を保持する会話ログ。"""

    window_sec: float = 600.0
    max_items: int = 400
    items: deque = field(default_factory=deque)

    def add(self, text: str, speaker: str = "会話", t: float | None = None) -> Utterance:
        u = Utterance(t if t is not None else time.time(), speaker, text.strip())
        self.items.append(u)
        self.prune(u.t)
        return u

    def prune(self, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        while self.items and (now - self.items[0].t > self.window_sec or len(self.items) > self.max_items):
            self.items.popleft()

    def render(self) -> str:
        lines = []
        for u in self.items:
            ts = time.strftime("%H:%M:%S", time.localtime(u.t))
            lines.append(f"[{ts}] {u.speaker}: {u.text}")
        return "\n".join(lines)


_KATA_TO_HIRA = {chr(c): chr(c - 0x60) for c in range(0x30A1, 0x30F7)}


def normalize(text: str) -> str:
    """カタカナ→ひらがな、英字小文字化、空白・句読点除去。"""
    text = text.lower().translate(str.maketrans(_KATA_TO_HIRA))
    return re.sub(r"[\s、。,.!?！？「」『』・ー―\-]", "", text)


class WakeDetector:
    def __init__(self, wake_words: list[str] | None = None):
        words = wake_words or DEFAULT_WAKE_WORDS
        # 長音「ー」も normalize で除去されるので、比較は正規化後同士で行う
        self.words = sorted({normalize(w) for w in words if w.strip()}, key=len, reverse=True)

    def find(self, text: str) -> tuple[bool, str]:
        """(呼ばれたか, 呼びかけ以降の本文) を返す。"""
        norm = normalize(text)
        for w in self.words:
            idx = norm.find(w)
            if idx >= 0:
                return True, norm[idx + len(w):]
        return False, ""


def build_user_message(transcript: Transcript, trigger_text: str) -> str:
    return (
        "<会話ログ>\n"
        f"{transcript.render()}\n"
        "</会話ログ>\n\n"
        f"直前の呼びかけ: 「{trigger_text}」\n"
        "この流れを踏まえて、あなたの発言だけを出力してください。"
    )


_SENT_END = re.compile(r"(.+?[。！？!?\n])", re.S)


class SentenceChunker:
    """ストリーミングで届くテキストを文単位に区切る（読み上げ開始を早めるため）。"""

    def __init__(self) -> None:
        self.buf = ""

    def feed(self, delta: str) -> list[str]:
        self.buf += delta
        out = []
        while True:
            m = _SENT_END.match(self.buf)
            if not m:
                break
            s = m.group(1).strip()
            self.buf = self.buf[m.end():]
            if s:
                out.append(s)
        return out

    def flush(self) -> list[str]:
        s, self.buf = self.buf.strip(), ""
        return [s] if s else []


# ---------------------------------------------------------------- 音声デバイス
# Zoom 連携用の仮想オーディオデバイス名（--zoom で使う）
#   input : Zoom の「スピーカー」に設定する側を、こちらが録音する
#   output: こちらが Claude の声を流し、Zoom の「マイク」に設定する側
ZOOM_PRESETS = {
    "darwin": {"input": "BlackHole 2ch", "output": "BlackHole 16ch"},
    "win32": {"input": "CABLE Output", "output": "CABLE-A Input"},
}


def resolve_device(spec, devices: list[dict], kind: str):
    """デバイス番号 or 名前の一部 から sounddevice のデバイス番号を返す。

    kind は "input" か "output"。spec が None なら None（既定デバイス）を返す。
    """
    if spec is None or spec == "":
        return None
    if isinstance(spec, int) or str(spec).isdigit():
        return int(spec)
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    needle = str(spec).lower()
    matches = [i for i, d in enumerate(devices) if needle in d["name"].lower() and d.get(key, 0) > 0]
    if not matches:
        names = [d["name"] for d in devices if d.get(key, 0) > 0]
        raise ValueError(f"{kind} デバイス「{spec}」が見つかりません。候補: {names}")
    # 完全一致を優先
    exact = [i for i in matches if devices[i]["name"].lower() == needle]
    return (exact or matches)[0]
