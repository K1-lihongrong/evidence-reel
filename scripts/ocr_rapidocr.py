#!/usr/bin/env python3
r"""ocr_rapidocr.py — 给 reel.py 用的批量 OCR 适配器。

**必须用 RapidOCR 那个 venv 的 python 跑**，不要用主流程的解释器：
    <rapidocr>\Scripts\python.exe ocr_rapidocr.py 图1.jpg 图2.jpg ...

每个图输出一行 JSON：{"img": 路径, "blocks": [{"text", "score", "box"}]}
一次进程内加载模型，所以多张图只付一次加载开销。

为什么要有这层适配器：reel.py 的主流程只需要「图 → 文字」，不该被绑定到某个
OCR 引擎。换 tesseract / PaddleOCR 只要照着这个输入输出约定再写一个即可。
"""
import json
import sys


def main(argv):
    # 别指望调用方传了 PYTHONIOENCODING：Windows 默认 GBK，中文会变成替换字符。
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    paths = [p for p in argv if p and not p.startswith("-")]
    if not paths:
        print("用法: ocr_rapidocr.py 图1.jpg [图2.jpg ...]", file=sys.stderr)
        return 2
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception as exc:
        print("需要 rapidocr_onnxruntime（请用 RapidOCR venv 的 python 运行）：%s" % exc,
              file=sys.stderr)
        return 2

    engine = RapidOCR()
    for path in paths:
        out = {"img": path, "blocks": []}
        try:
            result, _elapse = engine(path)
            for item in (result or []):
                box, text, score = item[0], item[1], item[2]
                out["blocks"].append({
                    "text": str(text),
                    "score": float(score),
                    "box": [[int(round(x)), int(round(y))] for x, y in box],
                })
        except Exception as exc:
            out["error"] = "%s: %s" % (type(exc).__name__, exc)
        print(json.dumps(out, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
