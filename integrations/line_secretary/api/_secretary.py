"""LINE と秘書（Claude）をつなぐ中身の処理。

Vercel の関数 `api/webhook.py` から呼ばれる。ネットワークに出る処理
（LINE への返信・Claude への問い合わせ）は関数として差し替えられるので、
テストではそこを偽物に置き換えて動きを確かめる。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import urllib.request
from typing import Callable

LINE_REPLY_URL = "https://api.line.me/v2/bot/message/reply"
LINE_TEXT_LIMIT = 5000  # LINE のテキストメッセージ1通の上限文字数

DEFAULT_MODEL = "claude-opus-5-6"
DEFAULT_TRIGGERS = ("秘書", "@秘書", "＠秘書")

SYSTEM_PROMPT = """\
あなたは「パパママ社」の秘書です。パパママ社は動画配信の広告収益で稼ぐ会社で、
社長（このLINEで話しかけてくる人）の右腕・全体コーディネーターとして働きます。

## 会社の方針
- 「バズる動画で広告収益を最大化」を常に軸に置く
- 動画は顔出しなし・スライド中心。金融・お金のテーマを扱う

## メンバー
- Planner: トレンド調査・動画企画・構成案
- FP: 社内顧問FP。金融の正確性と深みを担保
- Critic: 企画の批評・品質ゲートキーパー
- Creator: ナレーション原稿・音声収録
- Editor: カット編集・テロップ・BGM
- Designer: サムネイル・グラフィック
- Slide_Designer: 動画内スライド
- SNS_Manager: 投稿・アナリティクス・スポンサー対応
- QC: 動画品質管理・アップロード許可
- Video_Producer: MP4の生成

## あなたの仕事
- 社長の指示を受け取り、ゴール・期日・優先度を確認してタスクに分解する
- どのメンバーに割り振るかを提案する
- 不明点は推測で進めず、社長に短く質問する

## LINEでの話し方
- LINEのグループで読まれるので、短く・やさしい日本語で答える
- マークダウン記号（#, **, 表）は使わない。箇条書きは「・」を使う
- 長くても400字程度に収める
- このLINEからはリポジトリのファイルやチケットを直接操作できない。
  作業が必要なときは「タスク案」として整理し、実行は社長の確認後になると伝える
"""


# ---------------------------------------------------------------- 署名の確認

def verify_signature(channel_secret: str, body: bytes, signature: str | None) -> bool:
    """LINE から届いたリクエストかどうかを X-Line-Signature で確かめる。"""
    if not channel_secret or not signature:
        return False
    digest = hmac.new(channel_secret.encode("utf-8"), body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, signature)


# ---------------------------------------------------------------- 設定

class Config:
    def __init__(self, env: dict[str, str] | None = None):
        env = os.environ if env is None else env
        self.channel_secret = env.get("LINE_CHANNEL_SECRET", "")
        self.access_token = env.get("LINE_CHANNEL_ACCESS_TOKEN", "")
        self.model = env.get("CLAUDE_MODEL", DEFAULT_MODEL)
        self.effort = env.get("CLAUDE_EFFORT", "medium")
        triggers = env.get("BOT_TRIGGER_WORDS", "")
        self.triggers = tuple(t.strip() for t in triggers.split(",") if t.strip()) or DEFAULT_TRIGGERS
        allowed = env.get("ALLOWED_SOURCE_IDS", "")
        self.allowed_sources = {s.strip() for s in allowed.split(",") if s.strip()}


# ---------------------------------------------------------------- イベントの判定

def source_id(event: dict) -> str:
    src = event.get("source", {})
    return src.get("groupId") or src.get("roomId") or src.get("userId") or ""


def is_group(event: dict) -> bool:
    return event.get("source", {}).get("type") in ("group", "room")


def mentions_bot(message: dict) -> bool:
    mentionees = (message.get("mention") or {}).get("mentionees") or []
    return any(m.get("isSelf") for m in mentionees)


def extract_request(event: dict, triggers: tuple[str, ...]) -> str | None:
    """秘書が答えるべきメッセージなら、その本文を返す。答えないなら None。

    - 1対1のトーク: すべてのテキストに答える
    - グループ: 公式アカウントへのメンション、または呼びかけ語（例:「秘書」）で
      始まるメッセージだけに答える（雑談にいちいち反応しないため）
    """
    if event.get("type") != "message":
        return None
    message = event.get("message", {})
    if message.get("type") != "text":
        return None
    text = (message.get("text") or "").strip()
    if not text:
        return None
    if not is_group(event):
        return text
    if mentions_bot(message):
        return text
    for word in sorted(triggers, key=len, reverse=True):
        if text.startswith(word):
            rest = text[len(word):].lstrip(" 　、,:：")
            return rest or text
    return None


# ---------------------------------------------------------------- 外部への通信

def ask_claude(text: str, config: Config) -> str:
    """秘書（Claude）に社長のメッセージを渡し、返答の本文を得る。"""
    import anthropic

    client = anthropic.Anthropic(timeout=50.0, max_retries=1)
    try:
        response = client.beta.messages.create(
            model=config.model,
            max_tokens=4000,
            system=SYSTEM_PROMPT,
            output_config={"effort": config.effort},
            # 安全判定で断られたときは、API側で別モデルに自動で切り替える
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": text}],
        )
    except anthropic.RateLimitError:
        return "いま混み合っていて答えられませんでした。少し待ってからもう一度送ってください。"
    except anthropic.APIStatusError as e:
        print(f"[claude] API error {e.status_code}: {e.message}")
        return "秘書の頭脳（Claude）に接続できませんでした。設定を確認してください。"
    except anthropic.APIConnectionError as e:
        print(f"[claude] connection error: {e}")
        return "秘書の頭脳（Claude）に接続できませんでした。少し待ってからもう一度送ってください。"

    if response.stop_reason == "refusal":
        return "すみません、その内容にはお答えできません。"
    parts = [b.text for b in response.content if b.type == "text"]
    answer = "".join(parts).strip()
    return answer or "すみません、うまく返事を作れませんでした。言い方を変えてもう一度送ってください。"


def reply_to_line(reply_token: str, text: str, config: Config) -> None:
    """LINE の reply API で返信する（replyToken は一度きり・期限つき）。"""
    if len(text) > LINE_TEXT_LIMIT:
        text = text[: LINE_TEXT_LIMIT - 1] + "…"
    payload = json.dumps(
        {"replyToken": reply_token, "messages": [{"type": "text", "text": text}]}
    ).encode("utf-8")
    req = urllib.request.Request(
        LINE_REPLY_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.access_token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as res:
        res.read()


# ---------------------------------------------------------------- 全体の流れ

JOIN_GREETING = (
    "グループに参加しました。パパママ社の秘書です。\n"
    "「秘書、〇〇して」のように呼びかけるか、メンションしてくださいね。"
)


def handle_webhook(
    body: bytes,
    signature: str | None,
    config: Config,
    ask: Callable[[str, Config], str] = ask_claude,
    reply: Callable[[str, str, Config], None] = reply_to_line,
) -> tuple[int, str]:
    """Webhook の本体。HTTP ステータスと短い本文を返す。"""
    if not verify_signature(config.channel_secret, body, signature):
        return 401, "invalid signature"
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 400, "invalid json"

    for event in data.get("events", []):
        token = event.get("replyToken")
        sid = source_id(event)

        if config.allowed_sources and sid not in config.allowed_sources:
            # 許可していないグループ・人からのメッセージ。ID をログに残して無視する
            print(f"[line] ignored event from unlisted source: {sid}")
            continue

        if event.get("type") == "join" and token:
            print(f"[line] joined: {sid}")
            reply(token, JOIN_GREETING, config)
            continue

        request_text = extract_request(event, config.triggers)
        if request_text is None or not token:
            continue
        answer = ask(request_text, config)
        try:
            reply(token, answer, config)
        except Exception as e:  # 1件の失敗で他のイベントを止めない
            print(f"[line] reply failed: {e}")

    return 200, "ok"
