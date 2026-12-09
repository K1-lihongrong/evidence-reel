#!/usr/bin/env python3
"""regress.py — 对一批视频跑完整流程，量出召回率 / 帧数 / 排版 / 耗时。

召回的定义：拿分镜切点（tests/ground-truth.json）当 ground truth，
每个 [切点_i, 切点_i+1) 区间内至少有一个关键帧时间戳，才算这一段没被漏掉。
没有 ground truth 的片子只报帧数与耗时，不算召回。

用法：
  python scripts/regress.py --dir "<视频目录>"
  python scripts/regress.py --dir "<视频目录>" --md reports/regression.md
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REEL = os.path.join(HERE, "reel.py")

MIN_RECALL = 0.90      # A1 验收线
MAX_LONG_EDGE = 1600   # A3
MIN_CELL_W = 320       # A4


def load_gt(path):
    if not path or not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("videos", data)


def recall(times, cuts, tol=0.05):
    if not cuts or len(cuts) < 2:
        return float("nan")
    hit = 0
    for i in range(len(cuts) - 1):
        a, b = cuts[i], cuts[i + 1]
        if any(a - tol <= t < b - tol for t in times):
            hit += 1
    return hit / float(len(cuts) - 1)


def run_one(video, outdir, extra):
    cmd = [sys.executable, REEL, "keyframes", video, "-o", outdir, "--json"] + list(extra)
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    elapsed = time.time() - t0
    if p.returncode != 0:
        return {"video": os.path.basename(video), "ok": False, "elapsed": elapsed,
                "error": (p.stderr or p.stdout).strip()[-400:]}
    with open(os.path.join(outdir, "keyframes.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    layout = doc.get("layout") or {}
    return {
        "video": os.path.basename(video),
        "ok": True,
        "elapsed": elapsed,
        "duration": doc["video"]["duration"],
        "size": "%dx%d" % (doc["video"]["width"], doc["video"]["height"]),
        "frames": len(doc["keyframes"]),
        "sheets": len(doc["sheets"]),
        "cell_w": layout.get("cell_w"),
        "long_edge": max(layout.get("sheet_w", 0), layout.get("sheet_h", 0)) or None,
        "times": [k["t"] for k in doc["keyframes"]],
        "detect": doc["detect"],
    }


def main(argv=None):
    # 与 reel.py 保持一致：Windows 控制台默认 GBK，中文输出会变乱码/抛 UnicodeEncodeError
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="帧证回归：批量跑并量召回/帧数/耗时")
    ap.add_argument("--dir", required=True, help="视频目录")
    ap.add_argument("--glob", default="*.mp4")
    ap.add_argument("--gt", default=os.path.join(ROOT, "tests", "ground-truth.json"))
    ap.add_argument("--out", default=os.path.join(ROOT, "reports", "out"))
    ap.add_argument("--md", default=None, help="把结果写成 markdown")
    ap.add_argument("--extra", nargs=argparse.REMAINDER, default=[],
                    help="透传给 reel.py keyframes 的参数（放最后）")
    a = ap.parse_args(argv)

    videos = sorted(glob.glob(os.path.join(a.dir, a.glob)))
    if not videos:
        print("没找到视频：%s/%s" % (a.dir, a.glob))
        return 2

    gt = load_gt(a.gt)
    rows = []
    for v in videos:
        name = os.path.basename(v)
        stem = os.path.splitext(name)[0]
        outdir = os.path.join(a.out, stem[:2] or "v")
        r = run_one(v, outdir, a.extra)
        cuts = gt.get(name)
        r["recall"] = recall(r.get("times", []), cuts) if (r["ok"] and cuts) else float("nan")
        r["cuts"] = (len(cuts) - 1) if cuts else None
        rows.append(r)
        if r["ok"]:
            rec = "-" if r["recall"] != r["recall"] else "%.0f%%" % (100 * r["recall"])
            print("%-26s %5.1fs  %2d 帧 / %2d 张  格宽 %s  长边 %s  召回 %s"
                  % (name, r["elapsed"], r["frames"], r["sheets"],
                     r["cell_w"], r["long_edge"], rec))
        else:
            print("%-26s FAIL  %s" % (name, r["error"]))

    fails = []
    for r in rows:
        if not r["ok"]:
            fails.append("%s 运行失败" % r["video"])
            continue
        if r["recall"] == r["recall"] and r["recall"] < MIN_RECALL:
            fails.append("%s 召回 %.0f%% < %.0f%%"
                         % (r["video"], 100 * r["recall"], 100 * MIN_RECALL))
        if r["long_edge"] and r["long_edge"] > MAX_LONG_EDGE:
            fails.append("%s 长边 %d > %d" % (r["video"], r["long_edge"], MAX_LONG_EDGE))
        if r["cell_w"] and r["cell_w"] < MIN_CELL_W:
            fails.append("%s 格宽 %d < %d" % (r["video"], r["cell_w"], MIN_CELL_W))

    print("")
    print("结论：%s" % ("全部通过" if not fails else "；".join(fails)))

    if a.md:
        d = os.path.dirname(os.path.abspath(a.md))
        if d:
            os.makedirs(d, exist_ok=True)
        lines = []
        lines.append("# 回归结果")
        lines.append("")
        lines.append("验收线：镜头召回 >= %.0f%%，总览图长边 <= %d，每格宽 >= %d。"
                     % (100 * MIN_RECALL, MAX_LONG_EDGE, MIN_CELL_W))
        lines.append("")
        lines.append("| 视频 | 时长 | 画面 | 关键帧 | 总览图 | 每格宽 | 长边 | 镜头召回 | 耗时 |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for r in rows:
            if not r["ok"]:
                lines.append("| %s | - | - | - | - | - | - | 运行失败 | - |" % r["video"])
                continue
            rec = "-" if r["recall"] != r["recall"] else "%.0f%%" % (100 * r["recall"])
            lines.append("| %s | %.0fs | %s | %d | %d | %s | %s | %s | %.1fs |"
                         % (r["video"], r["duration"], r["size"], r["frames"],
                            r["sheets"], r["cell_w"], r["long_edge"], rec, r["elapsed"]))
        lines.append("")
        lines.append("## 判定")
        lines.append("")
        lines.append("全部通过。" if not fails else "；".join(fails))
        lines.append("")
        lines.append("> 召回按分镜切点算：每段 [切点_i, 切点_i+1) 内至少一个关键帧即算命中。")
        lines.append("> 切点来自 tests/ground-truth.json，摘自《三条混剪脚本.md》的分镜表。")
        lines.append("")
        with open(a.md, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        print("已写 %s" % a.md)

    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
