"""--ocr-cmd 解析与可执行文件校验的单元测试。

这里覆盖的是踩过的坑：shlex(posix=False) 会把引号留在 token 里，
导致「路径含空格的 python.exe」被 CreateProcess 判为找不到文件。

注意平台差异：Windows 用 CommandLineToArgvW（反斜杠是字面量），
POSIX 用 shlex 的 posix 模式（双引号外的反斜杠是转义符）——
所以断言要么写成两平台都成立的，要么显式按平台 skip。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import reel_ocr as ocr  # noqa: E402


class TestParseCmd(unittest.TestCase):
    def test_json_array(self):
        got = ocr.parse_cmd('["C:/a b/py.exe","C:/x/y.py"]')
        self.assertEqual(got, ["C:/a b/py.exe", "C:/x/y.py"])

    def test_quoted_path_with_space_is_one_token(self):
        got = ocr.parse_cmd('"C:/Program Files/Py/py.exe" C:/x/y.py')
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0], "C:/Program Files/Py/py.exe")
        self.assertEqual(got[1], "C:/x/y.py")

    def test_plain_two_tokens(self):
        self.assertEqual(ocr.parse_cmd("python a.py"), ["python", "a.py"])

    def test_quoted_windows_path_keeps_single_backslashes(self):
        # 两个平台都应如此：双引号内的反斜杠不充当转义符
        got = ocr.parse_cmd(r'"E:\tools\py.exe" x.py')
        self.assertEqual(got[0], r"E:\tools\py.exe")

    @unittest.skipUnless(os.name == "nt", "POSIX 把裸反斜杠当转义符，规则本就不同")
    def test_windows_backslashes_survive_unquoted(self):
        got = ocr.parse_cmd(r"E:\tools\py.exe x.py")
        self.assertEqual(got[0], r"E:\tools\py.exe")

    def test_empty_raises(self):
        with self.assertRaises(ocr.OcrError):
            ocr.parse_cmd("   ")

    def test_bad_json_raises_with_reason(self):
        with self.assertRaises(ocr.OcrError) as ctx:
            ocr.parse_cmd("[not json")
        self.assertIn("JSON", str(ctx.exception))


class TestEnsureExe(unittest.TestCase):
    def test_existing_interpreter_passes(self):
        ocr.ensure_exe([sys.executable])

    def test_missing_exe_raises_command_error_with_hint(self):
        with self.assertRaises(ocr.OcrCommandError) as ctx:
            ocr.ensure_exe(["C:/nope/definitely_missing.exe", "x.py"])
        msg = str(ctx.exception)
        self.assertIn("JSON", msg)          # 报错要教怎么写对
        self.assertIn("--ocr-cmd", msg)

    def test_command_error_is_a_kind_of_ocr_error(self):
        self.assertTrue(issubclass(ocr.OcrCommandError, ocr.OcrError))


if __name__ == "__main__":
    unittest.main()
