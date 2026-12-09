"""same_card 去重判定的单元测试。

跑法：python -m unittest discover -s tests -p "test_*.py"
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

from reel_diff import same_card  # noqa: E402


class TestSameCard(unittest.TestCase):
    def test_same_text_small_change_merges(self):
        self.assertTrue(same_card(0.30, same_text=True, both_blank=False))

    def test_same_text_big_change_keeps_both(self):
        self.assertFalse(same_card(0.60, same_text=True, both_blank=False))

    def test_different_text_never_merges(self):
        self.assertFalse(same_card(0.05, same_text=False, both_blank=False))

    def test_both_shaky_needs_much_smaller_change(self):
        # 0.30 在正常盘下会并，两边都认不准时不该并
        self.assertFalse(same_card(0.30, same_text=True, both_blank=False,
                                   both_shaky=True))
        # 但画面几乎没变，仍然可以并
        self.assertTrue(same_card(0.10, same_text=True, both_blank=False,
                                  both_shaky=True))

    def test_blank_frames_use_strict_gate(self):
        self.assertTrue(same_card(0.20, same_text=False, both_blank=True))
        self.assertFalse(same_card(0.26, same_text=False, both_blank=True))

    def test_blank_ignores_shaky_flag(self):
        # 都没字时 degraded 无意义（空画面不算不可靠）
        self.assertTrue(same_card(0.20, same_text=False, both_blank=True,
                                  both_shaky=True))


if __name__ == "__main__":
    unittest.main()
