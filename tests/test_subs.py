"""字幕解析与命中的单元测试（不碰视频）。

跑法：python -m unittest discover -s tests -p "test_*.py"
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import reel_subs as sub  # noqa: E402


BASIC = """1
00:00:00,000 --> 00:00:01,900
第一段

2
00:00:02,000 --> 00:00:03,900
第二段

"""


class TestParse(unittest.TestCase):
    def test_basic(self):
        cues = sub.parse_srt(BASIC)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0]["start"], 0.0)
        self.assertEqual(cues[0]["end"], 1.9)
        self.assertEqual(cues[1]["text"], "第二段")

    def test_crlf_and_bom(self):
        raw = "\ufeff" + BASIC.replace("\n", "\r\n")
        self.assertEqual(len(sub.parse_srt(raw)), 2)

    def test_dot_millis_and_missing_index(self):
        raw = "00:00:01.500 --> 00:00:02.750\nhello\n"
        cues = sub.parse_srt(raw)
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0]["start"], 1.5, places=3)
        self.assertAlmostEqual(cues[0]["end"], 2.75, places=3)

    def test_ass_and_html_tags_stripped(self):
        raw = "1\n00:00:00,000 --> 00:00:01,000\n{\\an8}<i>正文</i>\n"
        self.assertEqual(sub.parse_srt(raw)[0]["text"], "正文")

    def test_multiline_cue_joined(self):
        raw = "1\n00:00:00,000 --> 00:00:01,000\n上\n下\n"
        self.assertEqual(sub.parse_srt(raw)[0]["text"], "上 下")

    def test_empty_body_dropped(self):
        raw = "1\n00:00:00,000 --> 00:00:01,000\n{\\an8}\n"
        self.assertEqual(sub.parse_srt(raw), [])

    def test_end_before_start_dropped(self):
        raw = "1\n00:00:05,000 --> 00:00:01,000\nbad\n"
        self.assertEqual(sub.parse_srt(raw), [])


class TestLookup(unittest.TestCase):
    def setUp(self):
        self.cues = sub.parse_srt(BASIC)

    def test_text_at_inside(self):
        self.assertEqual(sub.text_at(self.cues, 2.5), "第二段")

    def test_text_at_exact_boundary(self):
        self.assertEqual(sub.text_at(self.cues, 2.0), "第二段")
        self.assertEqual(sub.text_at(self.cues, 1.9), "第一段")

    def test_text_at_near_miss_uses_window(self):
        # 1.95：上一句 1.9 结束、下一句 2.0 开始，等距离 -> 取先出现的那条
        self.assertEqual(sub.text_at(self.cues, 1.95, window=0.2), "第一段")
        # 明确更靠近下一句时，才取下一句
        self.assertEqual(sub.text_at(self.cues, 2.05, window=0.5), "第二段")

    def test_text_at_far_returns_none(self):
        self.assertIsNone(sub.text_at(self.cues, 9.0))

    def test_overlap_prefers_shorter_text(self):
        cues = sub.parse_srt(
            "1\n00:00:00,000 --> 00:00:05,000\n很长很长的一句台词\n\n"
            "2\n00:00:01,000 --> 00:00:02,000\n短\n")
        self.assertEqual(sub.text_at(cues, 1.5), "短")

    def test_coverage(self):
        self.assertAlmostEqual(sub.coverage(self.cues, [1.0, 2.5, 9.0]), 2 / 3)
        self.assertEqual(sub.coverage([], [1.0]), 0.0)


class TestStreamPick(unittest.TestCase):
    def test_prefers_default_text_track(self):
        tracks = [{"codec": "mov_text", "default": False},
                  {"codec": "subrip", "default": True}]
        self.assertEqual(sub.pick_text_stream(tracks)["codec"], "subrip")

    def test_bitmap_only_returns_none(self):
        tracks = [{"codec": "hdmv_pgs_subtitle", "default": True}]
        self.assertIsNone(sub.pick_text_stream(tracks))
        self.assertTrue(sub.has_only_bitmap(tracks))

    def test_no_tracks(self):
        self.assertIsNone(sub.pick_text_stream([]))
        self.assertFalse(sub.has_only_bitmap([]))

    def test_mixed_prefers_text(self):
        tracks = [{"codec": "hdmv_pgs_subtitle"}, {"codec": "ass"}]
        self.assertEqual(sub.pick_text_stream(tracks)["codec"], "ass")


if __name__ == "__main__":
    unittest.main()
