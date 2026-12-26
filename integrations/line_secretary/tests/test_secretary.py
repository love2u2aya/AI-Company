import base64
import hashlib
import hmac
import json
import os
import sys
import threading
import unittest
import urllib.request
from http.server import HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import _secretary as s  # noqa: E402

SECRET = "test-secret"


def sign(body: bytes, secret: str = SECRET) -> str:
    return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


def text_event(text, source_type="group", mention_self=False, token="tok"):
    src = {"type": source_type, "userId": "U1"}
    if source_type == "group":
        src["groupId"] = "G1"
    msg = {"type": "text", "id": "1", "text": text}
    if mention_self:
        msg["mention"] = {"mentionees": [{"index": 0, "length": 3, "isSelf": True}]}
    return {"type": "message", "replyToken": token, "source": src, "message": msg}


class Recorder:
    def __init__(self):
        self.asked, self.replied = [], []

    def ask(self, text, config):
        self.asked.append(text)
        return f"答え:{text}"

    def reply(self, token, text, config):
        self.replied.append((token, text))


def run(events, env=None, secret_for_sig=SECRET):
    cfg = s.Config({"LINE_CHANNEL_SECRET": SECRET, **(env or {})})
    body = json.dumps({"events": events}).encode()
    rec = Recorder()
    status, _ = s.handle_webhook(body, sign(body, secret_for_sig), cfg, rec.ask, rec.reply)
    return status, rec


class SignatureTest(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(s.verify_signature(SECRET, b"abc", sign(b"abc")))

    def test_invalid_or_missing(self):
        self.assertFalse(s.verify_signature(SECRET, b"abc", sign(b"abd")))
        self.assertFalse(s.verify_signature(SECRET, b"abc", None))
        self.assertFalse(s.verify_signature("", b"abc", sign(b"abc", "")))

    def test_bad_signature_rejected_before_anything_runs(self):
        status, rec = run([text_event("秘書 こんにちは")], secret_for_sig="wrong")
        self.assertEqual(status, 401)
        self.assertEqual(rec.asked, [])


class RoutingTest(unittest.TestCase):
    def test_verify_button_has_no_events(self):
        status, rec = run([])
        self.assertEqual(status, 200)
        self.assertEqual(rec.replied, [])

    def test_group_chatter_is_ignored(self):
        _, rec = run([text_event("今日のごはん何にする？")])
        self.assertEqual(rec.asked, [])

    def test_group_trigger_word(self):
        _, rec = run([text_event("秘書、来週の企画を3本考えて")])
        self.assertEqual(rec.asked, ["来週の企画を3本考えて"])
        self.assertEqual(rec.replied, [("tok", "答え:来週の企画を3本考えて")])

    def test_group_mention(self):
        _, rec = run([text_event("@パパママ秘書 進捗どう？", mention_self=True)])
        self.assertEqual(rec.asked, ["@パパママ秘書 進捗どう？"])

    def test_one_to_one_always_answers(self):
        _, rec = run([text_event("進捗どう？", source_type="user")])
        self.assertEqual(rec.asked, ["進捗どう？"])

    def test_join_greets_without_claude(self):
        _, rec = run([{"type": "join", "replyToken": "t2", "source": {"type": "group", "groupId": "G1"}}])
        self.assertEqual(rec.asked, [])
        self.assertEqual(rec.replied, [("t2", s.JOIN_GREETING)])

    def test_allowlist(self):
        _, rec = run([text_event("秘書 こんにちは")], env={"ALLOWED_SOURCE_IDS": "G-other"})
        self.assertEqual(rec.asked, [])
        _, rec = run([text_event("秘書 こんにちは")], env={"ALLOWED_SOURCE_IDS": "G1"})
        self.assertEqual(rec.asked, ["こんにちは"])

    def test_custom_trigger_words(self):
        _, rec = run([text_event("ひしょ 元気？")], env={"BOT_TRIGGER_WORDS": "ひしょ"})
        self.assertEqual(rec.asked, ["元気？"])


class ClaudeRequestShapeTest(unittest.TestCase):
    """SDK が実際に組み立てる HTTP リクエストを横取りして中身を確かめる（課金なし）。"""

    def test_request_body(self):
        import anthropic
        import httpx2 as httpx

        captured = {}

        def fake(request: httpx.Request):
            captured["body"] = json.loads(request.content)
            captured["beta"] = request.headers.get("anthropic-beta")
            return httpx.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant",
                "model": "claude-opus-5-6", "stop_reason": "end_turn", "stop_sequence": None,
                "content": [{"type": "text", "text": "了解です"}],
                "usage": {"input_tokens": 1, "output_tokens": 1},
            })

        original = anthropic.Anthropic

        def patched(**kw):
            return original(api_key="x", http_client=httpx.Client(transport=httpx.MockTransport(fake)), **kw)

        anthropic.Anthropic = patched
        try:
            answer = s.ask_claude("こんにちは", s.Config({}))
        finally:
            anthropic.Anthropic = original

        self.assertEqual(answer, "了解です")
        body = captured["body"]
        self.assertEqual(body["model"], "claude-opus-5-6")
        self.assertEqual(body["fallbacks"], "default")
        self.assertEqual(body["output_config"], {"effort": "medium"})
        self.assertIn("server-side-fallback-2026-07-01", captured["beta"])


class HttpHandlerTest(unittest.TestCase):
    """Vercel と同じ BaseHTTPRequestHandler を実際に立てて叩く。"""

    def test_round_trip(self):
        os.environ["LINE_CHANNEL_SECRET"] = SECRET
        import webhook

        replied = []
        defaults = s.handle_webhook.__defaults__
        s.handle_webhook.__defaults__ = (lambda t, c: "はい", lambda tok, t, c: replied.append(t))
        server = HTTPServer(("127.0.0.1", 0), webhook.handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/api/webhook"
            body = json.dumps({"events": [text_event("秘書 テスト")]}).encode()
            req = urllib.request.Request(url, data=body, method="POST",
                                         headers={"X-Line-Signature": sign(body)})
            with urllib.request.urlopen(req) as res:
                self.assertEqual(res.status, 200)
            self.assertEqual(replied, ["はい"])
        finally:
            server.shutdown()
            s.handle_webhook.__defaults__ = defaults


if __name__ == "__main__":
    unittest.main()
