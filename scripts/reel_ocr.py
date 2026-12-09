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
import shlex
import subprocess


class OcrError(RuntimeError):
    pass


def parse_cmd(spec: str) -> list[str]:
    """--ocr-cmd 既可以是一行命令（按 shell 规则切分），也可以是 JSON 数组。

    路径含空格时必须用 JSON 数组，否则引号规则很容易踩坑。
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
    return shlex.split(spec, posix=False)


def run_batch(cmd: list[str], images: list[str], timeout: float = 900.0) -> dict[str, list[dict]]:
    """一次进程跑完所有图，返回 {图片路径: [块]}。"""
    if not images:
        return {}
    out: dict[str, list[dict]] = {}
    proc = subprocess.run(cmd + images, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)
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


def fingerprint(blocks: list[dict], min_score: float = 0.5) -> str:
    """文本指纹：按阅读顺序（先上后下、同高先左后右）拼起来，去掉空白。

    同一张卡即使讲者动作很大、文字位置有 1~2 像素漂移，指纹也完全相同。
    """
    usable = [b for b in blocks if float(b.get("score", 0)) >= min_score and b.get("text")]
    usable.sort(key=lambda b: (round(_xy(b.get("box"))[1] / 40.0), _xy(b.get("box"))[0]))
    return "\u0001".join(_norm(b["text"]) for b in usable)


def text_of(blocks: list[dict], min_score: float = 0.5) -> str:
    """给人看的一行文本（进 keyframes.json，不印在图面上）。"""
    usable = [b for b in blocks if float(b.get("score", 0)) >= min_score and b.get("text")]
    usable.sort(key=lambda b: (round(_xy(b.get("box"))[1] / 40.0), _xy(b.get("box"))[0]))
    return " / ".join(str(b["text"]).strip() for b in usable)
