#!/usr/bin/env python3
"""make_sample_zh.py — 生成一段带中文字幕的样片，用来验证 OCR→JSON→检索 这条链的编码。

为什么需要它：仓库自带的 tests/sample/sample.mp4 是彩条 + 时间码，**不含任何中文**，
所以它验证不了「keyframes.json 里中文会不会乱码」。

为什么用脚本现生成而不是提交视频：渲染中文要用到字体，不想把一个含商用字体的
视频文件塞进仓库；脚本在本机挑一个可用字体画一帧，再用 ffmpeg 合成。

用法：
    python tests/make_sample_zh.py [-o out.mp4]
只依赖 Pillow + ffmpeg（主流程本来就要）。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

LINES = ["第一段：视频取证测试", "第二段：屏幕文字识别", "第三段：中文编码校验"]

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]


def pick_font(size: int):
    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size), path
            except Exception:
                continue
    raise SystemExit(
        "找不到可用的中文字体。请装一个（如 Noto Sans CJK），或用 --font 指定。")


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="生成带中文字幕的测试样片")
    ap.add_argument("-o", "--out", default=os.path.join("tests", "sample", "sample_zh.mp4"))
    ap.add_argument("--font", default=None, help="指定中文字体文件")
    ap.add_argument("--seconds", type=float, default=6.0)
    ap.add_argument("--size", default="640x360")
    a = ap.parse_args(argv)

    w, h = (int(x) for x in a.size.lower().split("x"))
    font = ImageFont.truetype(a.font, 44) if a.font else pick_font(44)[0]

    tmp = tempfile.mkdtemp(prefix="reel_zh_")
    per = a.seconds / len(LINES)
    frames = []
    for i, line in enumerate(LINES):
        img = Image.new("RGB", (w, h), (250, 248, 244))
        d = ImageDraw.Draw(img)
        d.rectangle([0, h - 120, w, h], fill=(16, 16, 16))
        d.text((28, h - 96), line, fill=(255, 228, 64), font=font)
        d.text((28, 28), "frame %d / %d" % (i + 1, len(LINES)), fill=(60, 60, 60))
        p = os.path.join(tmp, "f%02d.png" % i)
        img.save(p)
        frames.append((p, per))

    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        for p, dur in frames:
            fh.write("file '%s'\n" % p.replace("\\", "/"))
            fh.write("duration %.3f\n" % dur)
        fh.write("file '%s'\n" % frames[-1][0].replace("\\", "/"))

    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    ffmpeg = os.environ.get("VV_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
           "-f", "lavfi", "-i", "sine=frequency=440:duration=%.2f" % a.seconds,
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "30",
           "-c:a", "aac", "-b:a", "64k", "-shortest", a.out]
    proc = subprocess.run(cmd, capture_output=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if proc.returncode != 0:
        raise SystemExit("ffmpeg 合成失败：\n" + proc.stderr.decode("utf-8", "replace")[-600:])
    print("已生成 %s（%s，%.1f 秒，三屏中文）" % (a.out, a.size, a.seconds))
    print("下一步：python scripts/reel.py keyframes \"%s\" -o out --ocr-cmd '<自检给出的命令>'" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
