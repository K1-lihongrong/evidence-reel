"""limit_reasons 的单元测试 —— 只测纯函数，不碰视频。

跑法：python -m unittest discover -s tests -p "test_*.py"
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

from reel_diff import limit_reasons  # noqa: E402


class TestLimitReasons(unittest.TestCase):
    def test_no_limits_when_nothing_was_cut(self):
        self.assertEqual(limit_reasons(wanted=20, kept=20, max_frames=32), [])

    def test_max_frames_reason_carries_numbers(self):
        got = limit_reasons(wanted=292, kept=96, max_frames=96)
        self.assertEqual(len(got), 1)
        r = got[0]
        self.assertEqual(r["reason"], "max_frames")
        self.assertEqual((r["wanted"], r["kept"], r["limit"]), (292, 96, 96))
        self.assertIn("--range", r["fix"])

    def test_min_gap_reason_only_when_gaps_reported(self):
        got = limit_reasons(wanted=10, kept=10, max_frames=32,
                            unpatched_gaps=3, max_gap=4.0)
        self.assertEqual([r["reason"] for r in got], ["min_gap"])
        self.assertEqual(got[0]["gaps"], 3)
        self.assertEqual(got[0]["max_gap"], 4.0)

    def test_both_reasons_can_coexist(self):
        got = limit_reasons(wanted=200, kept=96, max_frames=96,
                            unpatched_gaps=1, max_gap=4.0)
        self.assertEqual([r["reason"] for r in got], ["max_frames", "min_gap"])

    def test_kept_larger_than_wanted_is_not_a_limit(self):
        # 防御：kept > wanted 不该报「被裁」
        self.assertEqual(limit_reasons(wanted=10, kept=12, max_frames=32), [])


if __name__ == "__main__":
    unittest.main()
