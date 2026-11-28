#!/usr/bin/env python3
"""常時リスニング型 Claude 会話システム。

マイクの音声を常に文字起こしして会話ログに貯め、
「クロード」と呼ばれたら直近の会話の流れを読んで Claude が音声で発言する。

使い方:
    python listener.py               # マイクで常時リスニング
    python listener.py --text        # キーボード入力で会話をシミュレート（マイク不要）
    python listener.py --list-devices
"""
from __future__ import annotations

import argparse
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

from core import (
    DEFAULT_WAKE_WORDS,
    SYSTEM_PROMPT,
    SentenceChunker,
    Transcript,
    ZOOM_PRESETS,
    WakeDetector,
    build_user_message,
    resolve_device,
)

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_LEN = SAMPLE_RATE * FRAME_MS // 1000


# ---------------------------------------------------------------- 読み上げ (TTS)
class Speaker:
    """OS に応じた読み上げ。読み上げ中は is_speaking が立ち、マイク入力を無視する。

    output_device を指定すると、音声をいったん WAV に書き出してからそのデバイスで再生する
    （Zoom 用の仮想オーディオに Claude の声を流すときに使う）。Mac / Windows / Linux 共通。
    """

    JA_VOICE_HINTS = ("japanese", "ja_jp", "ja-jp", "haruka", "ayumi", "ichiro", "sayaka", "nanami", "kyoko")

    def __init__(self, backend: str = "auto", voice: str | None = None, output_device=None,
                 voicevox_url: str = "http://127.0.0.1:50021", speed: float = 1.0):
        self.is_speaking = threading.Event()
        self.q: queue.Queue[str | None] = queue.Queue()
        self.voicevox_url = voicevox_url.rstrip("/")
        self.speed = speed
        self.backend = self._pick(backend)
        self.voice = voice
        self.output_device = output_device
        self._engine = None
        threading.Thread(target=self._worker, daemon=True).start()

    def _voicevox_alive(self) -> bool:
        import urllib.request
        try:
            with urllib.request.urlopen(f"{self.voicevox_url}/version", timeout=1.5):
                return True
        except Exception:
            return False

    def _pick(self, backend: str) -> str:
        if backend != "auto":
            return backend
        if self._voicevox_alive():  # VOICEVOX / AivisSpeech が起動していれば最優先
            return "voicevox"
        if sys.platform == "darwin" and shutil.which("say"):
            return "say"
        if shutil.which("espeak-ng"):
            return "espeak-ng"
        try:
            import pyttsx3  # noqa: F401
            return "pyttsx3"
        except ImportError:
            return "none"

    def say(self, text: str) -> None:
        self.q.put(text)

    def wait(self) -> None:
        self.q.join()

    # --- pyttsx3（Windows の標準音声）: 日本語の声を自動で選ぶ
    def _pyttsx3(self):
        if self._engine is None:
            import pyttsx3
            self._engine = pyttsx3.init()
            want = (self.voice or "").lower()
            for v in self._engine.getProperty("voices"):
                desc = f"{v.id} {v.name} {getattr(v, 'languages', '')}".lower()
                if (want and want in desc) or (not want and any(h in desc for h in self.JA_VOICE_HINTS)):
                    self._engine.setProperty("voice", v.id)
                    break
        return self._engine

    def _speak_direct(self, text: str) -> None:
        """既定のスピーカーで直接読み上げる。"""
        if self.backend == "say":
            subprocess.run(["say", "-v", self.voice or "Kyoko", text], check=False)
        elif self.backend == "espeak-ng":
            subprocess.run(["espeak-ng", "-v", self.voice or "ja", text], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif self.backend == "pyttsx3":
            eng = self._pyttsx3()
            eng.say(text)
            eng.runAndWait()

    def _voicevox(self, text: str, path: str) -> bool:
        """VOICEVOX 互換エンジン（VOICEVOX / AivisSpeech など）の HTTP API で WAV を作る。"""
        import json
        import urllib.parse
        import urllib.request

        speaker = self.voice or "3"  # 3 = ずんだもん（ノーマル）。--voice で番号指定
        qs = urllib.parse.urlencode({"text": text, "speaker": speaker})
        req = urllib.request.Request(f"{self.voicevox_url}/audio_query?{qs}", method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            query = json.loads(r.read())
        query["speedScale"] = self.speed
        req = urllib.request.Request(
            f"{self.voicevox_url}/synthesis?speaker={urllib.parse.quote(str(speaker))}",
            data=json.dumps(query).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())
        return os.path.getsize(path) > 44

    def synthesize(self, text: str, path: str) -> bool:
        """text を WAV ファイルに書き出す。"""
        if self.backend == "voicevox":
            return self._voicevox(text, path)
        if self.backend == "say":
            r = subprocess.run(["say", "-v", self.voice or "Kyoko", "-o", path,
                                "--data-format=LEI16@22050", text], check=False)
            return r.returncode == 0
        if self.backend == "espeak-ng":
            r = subprocess.run(["espeak-ng", "-v", self.voice or "ja", "-w", path, text], check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return r.returncode == 0
        if self.backend == "pyttsx3":
            eng = self._pyttsx3()
            eng.save_to_file(text, path)
            eng.runAndWait()
            return os.path.exists(path) and os.path.getsize(path) > 44
        return False

    def _play_on_device(self, text: str) -> None:
        import tempfile
        import wave

        import numpy as np
        import sounddevice as sd

        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            if not self.synthesize(text, path):
                return
            with wave.open(path, "rb") as w:
                sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
                raw = w.readframes(w.getnframes())
            dtype = {1: np.int8, 2: np.int16, 4: np.int32}[width]
            data = np.frombuffer(raw, dtype=dtype).astype(np.float32) / float(np.iinfo(dtype).max)
            data = data.reshape(-1, ch).mean(axis=1)
            # 仮想デバイスは 44.1k/48k しか受け付けないことが多いので、デバイスの標準レートに変換
            dev_sr = int(sd.query_devices(self.output_device, "output")["default_samplerate"])
            if dev_sr != sr and len(data) > 1:
                n = int(len(data) * dev_sr / sr)
                data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
            sd.play(data.astype(np.float32), dev_sr, device=self.output_device)
            sd.wait()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def _speak_now(self, text: str) -> None:
        if self.output_device is None and self.backend != "voicevox":
            self._speak_direct(text)
        else:
            self._play_on_device(text)

    def _worker(self) -> None:
        while True:
            text = self.q.get()
            try:
                if text:
                    self.is_speaking.set()
                    self._speak_now(text)
            except Exception as e:  # 読み上げに失敗しても聞き取りは続ける
                print(f"  ↳ 読み上げエラー: {type(e).__name__}: {e}", flush=True)
            finally:
                if self.q.empty():
                    time.sleep(0.3)  # 残響を拾わないよう少し待つ
                    self.is_speaking.clear()
                self.q.task_done()


# ---------------------------------------------------------------- Claude
class ClaudeResponder:
    def __init__(self, model: str, effort: str, use_fallbacks: bool = True):
        import anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.use_fallbacks = use_fallbacks

    def respond(self, transcript: Transcript, trigger: str, on_sentence) -> str:
        """ストリーミングで応答を受け取り、文ができるたびに on_sentence を呼ぶ。"""
        chunker = SentenceChunker()
        kwargs = dict(
            model=self.model,
            max_tokens=2000,
            system=SYSTEM_PROMPT,
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},
            messages=[{"role": "user", "content": build_user_message(transcript, trigger)}],
        )
        if self.use_fallbacks:
            stream_ctx = self.client.beta.messages.stream(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        else:
            stream_ctx = self.client.messages.stream(**kwargs)

        parts: list[str] = []
        with stream_ctx as stream:
            for delta in stream.text_stream:
                parts.append(delta)
                for s in chunker.feed(delta):
                    on_sentence(s)
            final = stream.get_final_message()
        for s in chunker.flush():
            on_sentence(s)
        if final.stop_reason == "refusal":
            msg = "ごめんなさい、その話題にはお答えできません。"
            on_sentence(msg)
            return msg
        return "".join(parts).strip()


class DryRunResponder:
    """API を呼ばずにプロンプトを表示するだけ（動作確認用）。"""

    def respond(self, transcript: Transcript, trigger: str, on_sentence) -> str:
        print("\n----- Claude に送るプロンプト -----")
        print(build_user_message(transcript, trigger))
        print("-----------------------------------")
        msg = "（ドライラン）呼ばれました。"
        on_sentence(msg)
        return msg


# ---------------------------------------------------------------- 会話の司令塔
class Conversation:
    def __init__(self, responder, speaker: Speaker, transcript: Transcript, detector: WakeDetector,
                 followup_sec: float, log_path: str | None):
        self.responder = responder
        self.speaker = speaker
        self.transcript = transcript
        self.detector = detector
        self.followup_sec = followup_sec
        self.followup_until = 0.0
        self.pending_call_until = 0.0  # 「クロード」だけ言われた時、続きを待つ期限
        self.pending_text = ""
        self.log = open(log_path, "a", encoding="utf-8") if log_path else None
        self.lock = threading.Lock()
        self.busy = threading.Event()  # 応答生成〜読み上げ中（マイク入力を無視する）

    def _log(self, line: str) -> None:
        print(line, flush=True)
        if self.log:
            self.log.write(line + "\n")
            self.log.flush()

    def hear(self, text: str, speaker_name: str = "会話") -> None:
        text = text.strip()
        if not text:
            return
        with self.lock:
            now = time.time()
            self.transcript.add(text, speaker_name, now)
            self._log(f"[{time.strftime('%H:%M:%S')}] {speaker_name}: {text}")

            called, rest = self.detector.find(text)
            if called and len(rest) < 2:
                # 名前だけ呼ばれた → 次の発話を用件として待つ（最大6秒）
                self.pending_call_until = now + 6.0
                self.pending_text = text
                self.speaker.say("はい。")
                return
            if not called and now < self.pending_call_until:
                called, text = True, f"{self.pending_text} {text}"
            elif not called and now < self.followup_until:
                called = True  # 直前の発言への続きの会話とみなす
            if not called:
                return
            self.pending_call_until = 0.0
            self._answer(text)

    def _answer(self, trigger: str) -> None:
        self._log("  ↳ Claude 考え中…")
        self.busy.set()
        try:
            self._answer_inner(trigger)
        finally:
            self.speaker.wait()
            self.busy.clear()

    def _answer_inner(self, trigger: str) -> None:
        try:
            reply = self.responder.respond(self.transcript, trigger, self.speaker.say)
        except Exception as e:  # ネットワーク等。会話の聞き取りは止めない
            self._log(f"  ↳ エラー: {type(e).__name__}: {e}")
            self.speaker.say("すみません、うまく繋がりませんでした。")
            return
        self.transcript.add(reply, "Claude")
        self._log(f"[{time.strftime('%H:%M:%S')}] Claude: {reply}")
        self.speaker.wait()
        if self.followup_sec > 0:
            self.followup_until = time.time() + self.followup_sec


# ---------------------------------------------------------------- 音声入力 + 文字起こし
class MicTranscriber:
    """エネルギーベースの簡易VADで発話を区切り、faster-whisper で文字起こしする。"""

    def __init__(self, conv: Conversation, speaker: Speaker, model_size: str, device,
                 silence_ms: int, threshold: float | None, compute_type: str):
        import numpy as np
        import sounddevice as sd
        from faster_whisper import WhisperModel

        self.np, self.sd = np, sd
        self.conv, self.speaker = conv, speaker
        self.device = device
        self.silence_frames = max(1, silence_ms // FRAME_MS)
        self.fixed_threshold = threshold
        print(f"文字起こしモデル {model_size} を読み込み中…（初回はダウンロードします）", flush=True)
        self.model = WhisperModel(model_size, device="auto", compute_type=compute_type)
        self.audio_q: queue.Queue = queue.Queue()
        self.segment_q: queue.Queue = queue.Queue()

    def _callback(self, indata, frames, t, status):
        self.audio_q.put(indata[:, 0].copy())

    def _segmenter(self):
        np = self.np
        noise = 0.01
        voiced, silent, speaking = [], 0, False
        pre_roll: list = []
        buf = np.zeros(0, dtype=np.float32)
        while True:
            buf = np.concatenate([buf, self.audio_q.get()])
            while len(buf) >= FRAME_LEN:
                frame, buf = buf[:FRAME_LEN], buf[FRAME_LEN:]
                if self.speaker.is_speaking.is_set() or self.conv.busy.is_set():
                    voiced, silent, speaking, pre_roll = [], 0, False, []
                    continue
                rms = float(np.sqrt(np.mean(frame ** 2)))
                thr = self.fixed_threshold or max(0.006, noise * 3.0)
                if rms > thr:
                    if not speaking:
                        speaking, voiced = True, list(pre_roll)
                    voiced.append(frame)
                    silent = 0
                elif speaking:
                    voiced.append(frame)
                    silent += 1
                    if silent >= self.silence_frames:
                        if len(voiced) * FRAME_MS >= 400:  # 0.4秒未満の物音は捨てる
                            self.segment_q.put(np.concatenate(voiced))
                        voiced, silent, speaking = [], 0, False
                    elif len(voiced) * FRAME_MS > 25000:  # 長すぎる発話は区切る
                        self.segment_q.put(np.concatenate(voiced))
                        voiced, silent = [], 0
                else:
                    noise = 0.95 * noise + 0.05 * rms  # 環境ノイズを追従
                    pre_roll = (pre_roll + [frame])[-10:]

    def _recognizer(self):
        prompt_hint = "クロード、"  # 名前を正しく書き起こしやすくするヒント
        while True:
            audio = self.segment_q.get()
            segments, _ = self.model.transcribe(
                audio, language="ja", beam_size=1, vad_filter=False,
                initial_prompt=prompt_hint, condition_on_previous_text=False,
            )
            text = "".join(s.text for s in segments).strip()
            if text:
                threading.Thread(target=self.conv.hear, args=(text,), daemon=True).start()

    def run(self):
        threading.Thread(target=self._segmenter, daemon=True).start()
        threading.Thread(target=self._recognizer, daemon=True).start()
        with self.sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                 blocksize=FRAME_LEN, device=self.device, callback=self._callback):
            print("🎙  聞き取り中です。「クロード、〜」と呼びかけてください。（Ctrl+C で終了）", flush=True)
            while True:
                time.sleep(1)


# ---------------------------------------------------------------- エントリポイント
def main() -> None:
    p = argparse.ArgumentParser(description="常時リスニング型 Claude 会話システム")
    p.add_argument("--text", action="store_true", help="マイクの代わりにキーボード入力で会話する")
    p.add_argument("--dry-run", action="store_true", help="Claude API を呼ばずにプロンプトを表示")
    p.add_argument("--model", default=os.environ.get("CLAUDE_MODEL", "claude-opus-5-5"))
    p.add_argument("--effort", default=os.environ.get("CLAUDE_EFFORT", "low"),
                   choices=["low", "medium", "high", "xhigh", "max"],
                   help="思考の深さ。会話のテンポ重視なら low（既定）")
    p.add_argument("--no-fallbacks", action="store_true",
                   help="サーバー側フォールバック（応答拒否時の別モデル再試行）を無効化")
    p.add_argument("--wake", default=",".join(DEFAULT_WAKE_WORDS), help="呼びかけ語（カンマ区切り）")
    p.add_argument("--context-min", type=float, default=10, help="Claude に渡す会話ログの長さ（分）")
    p.add_argument("--followup-sec", type=float, default=0,
                   help="Claude の発言後、この秒数は名前なしでも続けて話しかけられる（0で無効）")
    p.add_argument("--whisper-model", default="small", help="faster-whisper のモデル (tiny/base/small/medium/large-v3)")
    p.add_argument("--compute-type", default="int8", help="faster-whisper の compute_type")
    p.add_argument("--device", default=None,
                   help="入力デバイス（番号 or 名前の一部。--list-devices で確認）")
    p.add_argument("--output-device", default=None,
                   help="Claude の声を流す出力デバイス（番号 or 名前の一部）。未指定なら既定のスピーカー")
    p.add_argument("--zoom", action="store_true",
                   help="Zoom 連携モード。仮想オーディオ（Mac: BlackHole / Windows: VB-CABLE）を自動で選ぶ")
    p.add_argument("--list-devices", action="store_true")
    p.add_argument("--silence-ms", type=int, default=700, help="この長さの無音で発話の区切りとみなす")
    p.add_argument("--threshold", type=float, default=None, help="音量しきい値（未指定なら自動）")
    p.add_argument("--tts", default="auto", choices=["auto", "voicevox", "say", "espeak-ng", "pyttsx3", "none"],
                   help="読み上げ方式。auto なら VOICEVOX が起動していれば優先して使う")
    p.add_argument("--voice", default=None,
                   help="声。VOICEVOX ならキャラクター番号（--list-voices で確認）、macOS なら Kyoko など")
    p.add_argument("--voicevox-url", default="http://127.0.0.1:50021",
                   help="VOICEVOX 互換エンジンの URL（AivisSpeech なら http://127.0.0.1:10101）")
    p.add_argument("--speed", type=float, default=1.0, help="読み上げ速度（VOICEVOX のみ。1.2 で少し速く）")
    p.add_argument("--list-voices", action="store_true", help="VOICEVOX のキャラクターと番号を一覧表示")
    p.add_argument("--log", default=None, help="会話ログを追記保存するファイル")
    a = p.parse_args()

    if a.list_voices:
        import json
        import urllib.request
        try:
            with urllib.request.urlopen(f"{a.voicevox_url.rstrip('/')}/speakers", timeout=5) as r:
                for sp in json.loads(r.read()):
                    styles = "、".join(f"{st['name']}={st['id']}" for st in sp["styles"])
                    print(f"{sp['name']}: {styles}")
        except Exception as e:
            sys.exit(f"VOICEVOX に接続できません（{a.voicevox_url}）: {e}\nVOICEVOX アプリを起動してください。")
        return

    if a.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        return

    in_dev, out_dev = a.device, a.output_device
    if a.zoom:
        preset = ZOOM_PRESETS.get(sys.platform)
        if not preset:
            sys.exit("--zoom は Mac / Windows 用です。Linux では --device / --output-device を指定してください。")
        in_dev, out_dev = in_dev or preset["input"], out_dev or preset["output"]
    if in_dev is not None or out_dev is not None:
        import sounddevice as sd
        devs = list(sd.query_devices())
        try:
            in_dev = resolve_device(in_dev, devs, "input")
            out_dev = resolve_device(out_dev, devs, "output")
        except ValueError as e:
            sys.exit(f"{e}\n仮想オーディオの導入手順は ZOOM.md を参照してください。")
        for label, idx in (("入力", in_dev), ("出力", out_dev)):
            if idx is not None:
                print(f"{label}デバイス: [{idx}] {devs[idx]['name']}", flush=True)

    speaker = Speaker(a.tts, a.voice, out_dev, a.voicevox_url, a.speed)
    responder = DryRunResponder() if a.dry_run else ClaudeResponder(a.model, a.effort, not a.no_fallbacks)
    conv = Conversation(
        responder, speaker,
        Transcript(window_sec=a.context_min * 60),
        WakeDetector([w for w in a.wake.split(",")]),
        a.followup_sec, a.log,
    )
    print(f"読み上げ: {speaker.backend} / モデル: {'dry-run' if a.dry_run else a.model}", flush=True)

    try:
        if a.text:
            print("テキストモード: 会話を1行ずつ入力（「名前: 発言」で話者指定可）。Ctrl+D で終了。")
            for line in sys.stdin:
                line = line.replace("：", ":")
                name, _, body = line.partition(":") if ":" in line[:12] else ("会話", "", line)
                conv.hear(body if body else line, name.strip() or "会話")
            speaker.wait()
        else:
            MicTranscriber(conv, speaker, a.whisper_model, in_dev, a.silence_ms,
                           a.threshold, a.compute_type).run()
    except KeyboardInterrupt:
        print("\n終了します。")


if __name__ == "__main__":
    main()
