#!/usr/bin/env python3
"""reel_ocr.py — 把「图 → 文字」接到主流程，但不绑定任何 OCR 引擎。

约定：--ocr-cmd 指一个可执行命令，它接收 N 个图片路径，**每个图输出一行 JSON**：
    {"img": "<路径>", "blocks": [{"text": "...", "score": 0.99, "box": [[x,y],...]}]}
自带适配器 scripts/ocr_rapidocr.py 满足这个约定；换 PaddleOCR / tesseract 只要再写一个。

为什么用「外部命令」而不是直接 import：OCR 引擎各有各的 venv、模型和依赖
（本机 RapidOCR 在独立 venv 里），主流程不能被其中一个绑死。
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess


class OcrError(RuntimeError):
    pass


class OcrCommandError(OcrError):
    """命令本身有问题（找不到可执行文件、引号没用对），不是 OCR 跑挂了。

    这两种失败必须分开：前者是用户得改命令行，后者换一张图或重试可能就好了。
    """


def _split_windows(spec: str) -> list[str] | None:
    r"""用 Windows 自己的命令行解析器切分（CommandLineToArgvW）。

    为什么不能用 shlex：posix=True 会把反斜杠当转义符，`E:\path` 被啃成 `E:path`；
    posix=False 又把引号原样留在 token 里，`"C:\a b\py.exe"` 变成带引号的字符串，
    于是 CreateProcess 找不到文件 —— 这正是踩过的坑。CommandLineToArgvW 与实际
    CreateProcess 用同一套规则，引号、反斜杠、空格都对。
    """
    try:
        import ctypes
        from ctypes import wintypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        fn = shell32.CommandLineToArgvW
        fn.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
        fn.restype = ctypes.POINTER(wintypes.LPWSTR)
        argc = ctypes.c_int(0)
        argv = fn(spec, ctypes.byref(argc))
        if not argv:
            return None
        try:
            return [argv[i] for i in range(argc.value)]
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))
    except Exception:
        return None


def parse_cmd(spec: str) -> list[str]:
    """--ocr-cmd 既可以是命令行（按平台规则切分），也可以是 JSON 数组。

    JSON 数组永远最稳：路径含空格、含引号、含中文都绕过了切分这一层。
    """
    spec = (spec or "").strip()
    if not spec:
        raise OcrError("--ocr-cmd 为空")
    if spec.startswith("["):
        try:
            parts = json.loads(spec)
        except Exception as exc:
            raise OcrError("--ocr-cmd 的 JSON 数组解析失败：%s" % exc)
        if not isinstance(parts, list) or not parts:
            raise OcrError("--ocr-cmd 的 JSON 数组必须是非空字符串数组")
        return [str(p) for p in parts]
    parts = (_split_windows(spec) if os.name == "nt"
             else shlex.split(spec, posix=True))
    if not parts:
        raise OcrError("--ocr-cmd 切分后为空：%r" % spec)
    return parts


def ensure_exe(cmd: list[str]) -> None:
    """命令的可执行文件找不到时，给一条能照着改的报错，而不是 FileNotFoundError。"""
    if not cmd:
        raise OcrCommandError("--ocr-cmd 为空")
    exe = cmd[0]
    if os.path.isfile(exe) or shutil.which(exe):
        return
    hint = (
        "找不到 OCR 命令的可执行文件：%r\n"
        "  路径含空格时两种写法都行，JSON 数组最稳：\n"
        "    --ocr-cmd '[\"C:/Python312/python.exe\",\"<仓库>/scripts/ocr_rapidocr.py\"]'\n"
        "  或者整段加引号（按 Windows 命令行规则切分）：\n"
        "    --ocr-cmd \"C:/Program Files/Python/python.exe <仓库>/scripts/ocr_rapidocr.py\""
        % exe
    )
    raise OcrCommandError(hint)


def run_batch(cmd: list[str], images: list[str], timeout: float = 900.0) -> dict[str, list[dict]]:
    """一次进程跑完所有图，返回 {图片路径: [块]}。"""
    if not images:
        return {}
    ensure_exe(cmd)
    out: dict[str, list[dict]] = {}
    # Windows 上子进程的 stdout 默认按 ANSI 代码页（GBK）编码，而我们按 UTF-8 读，
    # 中文识别结果就会变成替换字符 —— 实测「熬夜负债·账单01」会读成「��ҹ��ծ���˵�01」。
    # 对 Python 写的适配器，这两个变量就够了；其他语言自己在适配器里输出 UTF-8。
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    proc = subprocess.run(cmd + images, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout,
                          env=env)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
        raise OcrError("OCR 命令退出码 %d：\n%s" % (proc.returncode, "\n".join(tail)))
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            item = json.loads(line)
        except Exception:
            continue
        img = item.get("img")
        if not img:
            continue
        out[img] = item.get("blocks") or []
    missing = [p for p in images if p not in out]
    if missing and not out:
        raise OcrError("OCR 没有返回任何结果；检查 --ocr-cmd 是否按约定每个图输出一行 JSON")
    return out


def _norm(text: str) -> str:
    return "".join(text.split()).lower()


def _xy(box) -> tuple[float, float]:
    """取块左上角坐标。容忍 [[x,y],...]（四点框）和 [x,y]（Windows OCR 压平后）两种形状。"""
    try:
        first = box[0]
        if isinstance(first, (int, float)):
            return float(box[0]), float(box[1])
        return float(first[0]), float(first[1])
    except Exception:
        return 0.0, 0.0


def text_fingerprint(text: str) -> str:
    """给一段现成文本（字幕）算指纹 —— 与 OCR 文本用同一套归一化，才能互相判重。"""
    return _norm(text)


def fingerprint(blocks: list[dict], min_score: float = 0.5) -> str:
    """文本指纹：按阅读顺序（先上后下、同高先左后右）拼起来，去掉空白。

    同一张卡即使讲者动作很大、文字位置有 1~2 像素漂移，指纹也完全相同。
    """
    usable = [b for b in blocks if float(b.get("score", 0)) >= min_score and b.get("text")]
    usable.sort(key=lambda b: (round(_xy(b.get("box"))[1] / 40.0), _xy(b.get("box"))[0]))
    return "\u0001".join(_norm(b["text"]) for b in usable)


def confidence(blocks: list[dict], min_score: float = 0.5) -> dict:
    """可用文本块的置信度：{"mean","min","n"}。n==0 表示没认出任何字。

    「没认出字」和「认出一串不可靠的字」是两件事：前者是空画面，后者拿去判重
    会把两帧不同画面并成一帧 —— 静默丢证据，比多留几帧严重。
    """
    usable = [float(b.get("score", 0)) for b in blocks
              if float(b.get("score", 0)) >= min_score and b.get("text")]
    if not usable:
        return {"mean": 0.0, "min": 0.0, "n": 0}
    return {"mean": sum(usable) / len(usable), "min": min(usable), "n": len(usable)}


def text_of(blocks: list[dict], min_score: float = 0.5) -> str:
    """给人看的一行文本（进 keyframes.json，不印在图面上）。"""
    usable = [b for b in blocks if float(b.get("score", 0)) >= min_score and b.get("text")]
    usable.sort(key=lambda b: (round(_xy(b.get("box"))[1] / 40.0), _xy(b.get("box"))[0]))
    return " / ".join(str(b["text"]).strip() for b in usable)
