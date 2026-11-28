import unittest

from core import SentenceChunker, Transcript, WakeDetector, build_user_message


class WakeTest(unittest.TestCase):
    def setUp(self):
        self.d = WakeDetector()

    def test_detects_variants(self):
        for t in ["クロード、今日の天気は？", "ねえくろーど", "Claude どう思う", "くろうどさん教えて"]:
            self.assertTrue(self.d.find(t)[0], t)

    def test_ignores_unrelated(self):
        self.assertFalse(self.d.find("クラウドに保存しておいて")[0])
        self.assertFalse(self.d.find("今日の夕飯どうする？")[0])

    def test_rest_after_name(self):
        called, rest = self.d.find("クロード。")
        self.assertTrue(called)
        self.assertEqual(rest, "")
        self.assertTrue(len(self.d.find("クロード、明日の予定は")[1]) > 2)


class TranscriptTest(unittest.TestCase):
    def test_prunes_old(self):
        tr = Transcript(window_sec=60)
        tr.add("古い", t=0)
        tr.add("新しい", t=100)
        self.assertEqual([u.text for u in tr.items], ["新しい"])

    def test_prompt_contains_log(self):
        tr = Transcript()
        tr.add("夕飯なににする？", "パパ")
        msg = build_user_message(tr, "クロード、何がいいと思う？")
        self.assertIn("パパ: 夕飯なににする？", msg)
        self.assertIn("クロード、何がいいと思う？", msg)


class ChunkerTest(unittest.TestCase):
    def test_splits_sentences(self):
        c = SentenceChunker()
        out = c.feed("カレーはどう") + c.feed("でしょう。昨日は魚")
        self.assertEqual(out, ["カレーはどうでしょう。"])
        self.assertEqual(c.feed("でしたよね！また"), ["昨日は魚でしたよね！"])
        self.assertEqual(c.flush(), ["また"])


if __name__ == "__main__":
    unittest.main()
