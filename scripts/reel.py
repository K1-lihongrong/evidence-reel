#!/usr/bin/env python3
"""reel.py — 帧证（evidence-reel）命令行入口。

把一段视频压成「模型读得清」的证据包：关键帧总览图 + 原帧 + JSON 元数据，
并能对任意时间点做原分辨率取证与区域放大。

四条纪律写进实现里：
  1. 只产证据，不下语义结论；
  2. 总览图只用来定位，读准文字必须回原帧（grab）；
  3. 图面不印元数据，尺寸/时长/阈值一律进 keyframes.json；
  4. 总览图长边硬上限（默认 1600），格数不够就多分几张，绝不把格子压小。

子命令：
  probe      探测视频元数据
  keyframes  抽关键帧 + 总览图 + keyframes.json（主命令）
  grab       取任意时间点的原分辨率单帧，可裁剪/放大
  strip      把某段时间的画面带（如底部字幕）裁成窄条拼接，用于连续核对
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import reel_decode as dec          # noqa: E402
import reel_diff as dif            # noqa: E402
import reel_layout as lay          # noqa: E402
import reel_ocr as ocr             # noqa: E402
import reel_subs as subs           # noqa: E402

SCHEMA = "evidence-reel/1"


def _parse_crop(s: str | None):
    if not s:
        return None
    parts = [int(p) for p in s.replace("x", ",").split(",") if p.strip() != ""]
    if len(parts) != 4:
        raise SystemExit("--crop 需要四个整数：x,y,w,h")
    return (parts[0], parts[1], parts[2], parts[3])


def cmd_probe(a) -> int:
    info = dec.probe(a.video)
    data = dataclasses.asdict(info)
    if a.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def _parse_range(spec, total):
    """--range 55:120 → (55.0, 120.0)；只给一端时另一端取片头/片尾。"""
    if not spec:
        return 0.0, float(total)
    parts = spec.replace("s", "").split(":")
    if len(parts) != 2:
        raise SystemExit("--range 需要 A:B（秒），例如 55:120")
    lo = float(parts[0]) if parts[0].strip() else 0.0
    hi = float(parts[1]) if parts[1].strip() else float(total)
    lo = max(0.0, min(lo, total))
    hi = max(lo + 0.1, min(hi, total))
    return lo, hi


def cmd_keyframes(a) -> int:
    from PIL import Image

    info = dec.probe(a.video)
    t0, t1 = _parse_range(getattr(a, "t_range", None), info.duration)
    span = max(0.1, t1 - t0)
    outdir = os.path.abspath(a.out)
    frames_dir = os.path.join(outdir, "frames")
    os.makedirs(frames_dir, exist_ok=True)

    # 1) 低分辨率抽样：diff 的代价与源分辨率无关（--range 时只截区间，长视频局部加密靠它）
    arr, sfps = dec.sample_small(a.video, a.sample_fps, a.sample_width,
                                 start=t0, duration=(t1 - t0) if a.t_range else None)

    # 2) 双路差分 + 自适应阈值 + 等动画停稳
    res = dif.measure(arr, sensitivity=a.sensitivity, lo=a.thr_lo, hi=a.thr_hi,
                      lo_block=a.thr_block_lo, hi_block=a.thr_block_hi)
    # 关键帧上限：默认随时长走。固定 32 是给 60 秒片子调的，156 秒的快剪 MV
    # 实测 52 个事件全被裁掉，靠显式 --max-frames 才能救 —— 那不该让用户去猜。
    if a.max_frames and a.max_frames > 0:
        max_frames = a.max_frames
    else:
        max_frames = max(28, min(96, int(round(span / 2.2))))
    sel = dif.select(res, sfps, span, settle=a.settle,
                     min_gap=a.min_gap, max_gap=a.max_gap,
                     max_frames=max_frames, frames=arr,
                     dedupe_area=a.dedupe_area)

    # 3) 每个选中点取原帧
    keyframes = []
    for n, (idx, score) in enumerate(zip(sel.indices, sel.scores), start=1):
        t = round(min(info.duration, t0 + idx / sfps), 3)
        name = "kf_%03d_%06.3fs.jpg" % (n, t)
        rel = "frames/" + name
        dec.grab(a.video, t, os.path.join(outdir, rel), quality=2)
        keyframes.append({"index": n, "t": t, "score": round(float(score), 6),
                          "frame": rel, "_idx": int(idx)})

    # 3.4) 字幕优先：有现成文本就不必把像素猜成字
    subs_meta = None
    subs_note = None
    cues = None
    if a.subs != "off" and keyframes:
        try:
            if a.subs.startswith("srt:"):
                srt_path = a.subs[4:]
                if not os.path.isfile(srt_path):
                    print("错误：--subs 指定的文件不存在：%s" % srt_path, file=sys.stderr)
                    return 2
                cues = subs.load_srt_file(srt_path)
                subs_meta = {"source": "srt", "file": srt_path, "cues": len(cues)}
            elif info.subtitle_tracks:
                stream = subs.pick_text_stream(info.subtitle_tracks)
                if stream is None:
                    # 位图轨（PGS/VobSub）解出来不是文本，绝不冒充
                    subs_meta = {"source": "bitmap", "kind": "bitmap",
                                 "coverage": 0.0, "fell_back": True}
                else:
                    cues = subs.extract_embedded(a.video, stream["index"], dec)
                    subs_meta = {"source": "embedded", "stream": stream["index"],
                                 "codec": stream["codec"], "cues": len(cues)}
            if cues:
                cover = subs.coverage(cues, [kf["t"] for kf in keyframes])
                subs_meta["coverage"] = round(cover, 3)
                if cover < 0.2 and not a.subs.startswith("srt:"):
                    subs_meta["fell_back"] = True
                    print("字幕只覆盖 %.0f%% 的关键帧，回落 OCR" % (cover * 100),
                          file=sys.stderr)
                    cues = None
                else:
                    for kf in keyframes:
                        got = subs.text_at(cues, kf["t"])
                        if got:
                            kf["text"] = got
                            kf["text_source"] = subs_meta["source"]
                            kf["_fp"] = ocr.text_fingerprint(got)
        except (dec.DecodeError, OSError) as exc:
            subs_note = str(exc)
            print("字幕读取失败（继续）：%s" % exc, file=sys.stderr)

    # 3.5) 可选：OCR 出屏幕文字（进 JSON，不印在图上）
    # 已经有字幕文本的帧不再送 OCR —— 省时间，也避免同一段话出现两个版本
    ocr_note = None
    pending = [kf for kf in keyframes if "text_source" not in kf]
    if a.ocr_cmd and pending:
        try:
            blocks = ocr.run_batch(
                ocr.parse_cmd(a.ocr_cmd),
                [os.path.join(outdir, kf["frame"]) for kf in pending])
            if os.environ.get("REEL_DEBUG"):
                print("[debug] blocks=%d sample=%r want=%r"
                      % (len(blocks), next(iter(blocks), None),
                         os.path.join(outdir, keyframes[0]["frame"])), file=sys.stderr)
            for kf in pending:
                b = blocks.get(os.path.join(outdir, kf["frame"]), [])
                kf["text"] = ocr.text_of(b, a.ocr_min_score)
                kf["text_source"] = "ocr"
                kf["_fp"] = ocr.fingerprint(b, a.ocr_min_score)
                conf = ocr.confidence(b, a.ocr_min_score)
                kf["text_confidence"] = round(conf["mean"], 3) if conf["n"] else None
                # 空画面不算「不可靠」：那是没字，交给无字规则处理
                kf["text_degraded"] = bool(conf["n"]) and conf["mean"] < a.ocr_degrade_below
                kf["_degraded"] = kf["text_degraded"]
        except ocr.OcrCommandError as exc:
            # 用户显式给了 OCR 命令却用不上：说清楚、退出 2，不静默降级成无文字
            print("错误：%s" % exc, file=sys.stderr)
            return 2
        except ocr.OcrError as exc:
            ocr_note = str(exc)
            print("OCR 未生效（继续出图）：%s" % exc, file=sys.stderr)

    # 3.6) 可选：按文本指纹去重 —— 同一张卡、动作再大，文字不变就该丢
    text_dropped = 0
    if a.dedupe_text and any(kf.get("_fp") for kf in keyframes):
        kept = []
        for kf in keyframes:
            if kept:
                prev = kept[-1]
                ratio = dif.area_ratio(arr[prev["_idx"]], arr[kf["_idx"]])
                same_text = bool(kf.get("_fp")) and kf.get("_fp") == prev.get("_fp")
                both_blank = not kf.get("_fp") and not prev.get("_fp")
                both_shaky = bool(kf.get("_degraded")) and bool(prev.get("_degraded"))
                # 有字：文字相同 + 画面变化不大 -> 同一张卡
                # 两边都认不准：相同的乱码不算证据，必须画面几乎没变才敢并
                # 无字：口播/空镜里没字的帧彼此差别只有人动，给更严的面积闸
                if dif.same_card(ratio, same_text, both_blank, both_shaky):
                    text_dropped += 1
                    continue
            kept.append(kf)
        for kf in keyframes:
            if kf not in kept:
                try:
                    os.remove(os.path.join(outdir, kf["frame"]))
                except OSError:
                    pass
        # 重新编号（新号一定 <= 旧号，升序改名不会撞车）
        for n, kf in enumerate(kept, start=1):
            new_rel = "frames/kf_%03d_%06.3fs.jpg" % (n, kf["t"])
            if new_rel != kf["frame"]:
                os.replace(os.path.join(outdir, kf["frame"]),
                           os.path.join(outdir, new_rel))
            kf["frame"] = new_rel
            kf["index"] = n
        keyframes = kept

    # 4) 按画幅自动排版总览图
    sheets = []
    layout = None
    if not a.no_sheets and keyframes:
        aspect = info.height / max(1, info.width)
        plan = lay.plan_layout(len(keyframes), aspect, long_edge=a.long_edge,
                               min_cell_w=a.min_cell_width)
        per = plan.per_sheet
        for s in range(0, len(keyframes), per):
            chunk = keyframes[s:s + per]
            cells = []
            for kf in chunk:
                img = Image.open(os.path.join(outdir, kf["frame"]))
                cells.append((img, "#%03d %6.2fs" % (kf["index"], kf["t"])))
            sheet = lay.compose(cells, plan)
            name = "overview_%02d.jpg" % (s // per + 1)
            sheet.save(os.path.join(outdir, name), quality=92)
            sheets.append(name)
        layout = {
            "cols": plan.cols, "rows": plan.rows,
            "cell_w": plan.cell_w, "cell_h": plan.cell_h,
            "sheet_w": plan.sheet_w, "sheet_h": plan.sheet_h,
            "per_sheet": plan.per_sheet, "sheet_count": len(sheets),
        }

    doc = {
        "schema": SCHEMA,
        "video": dataclasses.asdict(info),
        "params": {
            "range": [round(t0, 3), round(t1, 3)],
            "sample_fps": a.sample_fps,
            "sample_width": a.sample_width,
            "sensitivity": a.sensitivity,
            "thr_lo": a.thr_lo,
            "thr_hi": a.thr_hi,
            "thr_block_lo": a.thr_block_lo,
            "thr_block_hi": a.thr_block_hi,
            "settle": a.settle,
            "min_gap": a.min_gap,
            "max_gap": a.max_gap,
            "max_frames": max_frames,
            "dedupe_area": a.dedupe_area,
            "dedupe_text": bool(a.dedupe_text),
            "subs": a.subs,
            "ocr": bool(a.ocr_cmd),
            "ocr_min_score": a.ocr_min_score,
            "ocr_degrade_below": a.ocr_degrade_below,
            "long_edge": a.long_edge,
            "min_cell_width": a.min_cell_width,
        },
        "detect": {
            "threshold": round(float(sel.threshold), 6),
            "block_threshold": round(float(sel.block_threshold), 6),
            "median_diff": round(float(sel.median), 6),
            "median_block_ratio": round(float(sel.median_block), 6),
            "changed_count": sel.change_count,
            "event_count": sel.event_count,
            "gap_filled": sel.gap_filled,
            "deduped": sel.deduped,
            "text_deduped": text_dropped,
            "ocr_error": ocr_note,
            "subs": subs_meta,
            "subs_error": subs_note,
            "sampled_frames": int(arr.shape[0]),
            "escalated": sel.escalated,      # 过渡字段，改读 limits
            "limits": sel.limits,
            "degenerate": bool(sel.degenerate),
        },
        "layout": layout,
        "keyframes": [{k: v for k, v in kf.items() if not k.startswith("_")}
                      for kf in keyframes],
        "sheets": sheets,
    }
    with open(os.path.join(outdir, "keyframes.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)

    if a.json:
        print(json.dumps({
            "schema": SCHEMA,
            "out_dir": outdir,
            "duration": info.duration,
            "size": [info.width, info.height],
            "keyframe_count": len(keyframes),
            "sheets": sheets,
            "layout": layout,
            "detect": doc["detect"],
        }, ensure_ascii=False))
    else:
        print("关键帧 %d 张，总览图 %d 张 -> %s"
              % (len(keyframes), len(sheets), outdir))
        if layout:
            print("每格 %dx%d，每张 %d 格（%d 列 x %d 行）"
                  % (layout["cell_w"], layout["cell_h"],
                     layout["per_sheet"], layout["cols"], layout["rows"]))
        print("阈值 %.4f（median %.4f），变化 %d 处"
              % (doc["detect"]["threshold"], doc["detect"]["median_diff"],
                 doc["detect"]["changed_count"]))
        for lim in doc["detect"]["limits"]:
            if lim["reason"] == "max_frames":
                print("注意：按上限裁剪 想要 %d 帧、保留 %d 帧（%s）"
                      % (lim["wanted"], lim["kept"], lim["fix"]))
            elif lim["reason"] == "min_gap":
                print("注意：%d 处间隔超过 %.1fs 但补不进帧（%s）"
                      % (lim["gaps"], lim["max_gap"], lim["fix"]))
    return 0


def cmd_ocr_check(a) -> int:
    """OCR 自检：按顺序探测可用后端、实测速度；缺的只报价，绝不自动安装。

    为什么只报价不装：装一个 OCR 后端要往用户环境塞 200MB 以上，还可能改坏
    他们已有的依赖。探到「没有」时给出准确命令与体积，让用户自己点头。
    """
    import shutil
    import tempfile
    import time

    from PIL import Image, ImageDraw, ImageFont

    # 自检图现场生成，不依赖仓库素材
    tmpdir = tempfile.mkdtemp(prefix="reel_ocr_")
    probe_img = os.path.join(tmpdir, "selftest.png")
    img = Image.new("RGB", (720, 180), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default(size=54)
    except TypeError:
        font = ImageFont.load_default()
    draw.text((28, 46), "FRAME OCR SELF TEST 1234", fill=(0, 0, 0), font=font)
    img.save(probe_img)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = []

    if a.ocr_cmd:
        try:
            candidates.append(("--ocr-cmd 显式指定", ocr.parse_cmd(a.ocr_cmd)))
        except ocr.OcrError as exc:
            print("错误：%s" % exc, file=sys.stderr)
            return 2

    # PATH 上的 rapidocr 是裸 CLI，输出不是我们的 JSON 契约 —— 不可直接用。
    # 但它和同 venv 的 python.exe 在同一层 Scripts/ 下，可以据此找到能用适配器的解释器。
    rapidocr_exe = shutil.which("rapidocr")
    venv_python = None
    if rapidocr_exe:
        # 同目录有 python.exe（venv 的 Scripts/ 情况）
        cand = os.path.join(os.path.dirname(rapidocr_exe), "python.exe")
        if os.path.isfile(cand):
            venv_python = cand
        elif rapidocr_exe.lower().endswith((".cmd", ".bat")):
            # 共享 bin/ 下的 wrapper：解释器路径写在 .cmd 里，读出来即可
            try:
                with open(rapidocr_exe, encoding="utf-8", errors="replace") as fh:
                    body = fh.read()
                import re
                m = re.search(r"([A-Za-z]:[^\n\"]*\.exe)", body)
                if m:
                    exe_in_wrapper = m.group(1)
                    # wrapper 一般直接调 venv 里的某个 exe；同目录的 python.exe 就是解释器
                    cand2 = (exe_in_wrapper if exe_in_wrapper.lower().endswith("python.exe")
                             else os.path.join(os.path.dirname(exe_in_wrapper), "python.exe"))
                    if os.path.isfile(cand2):
                        venv_python = cand2
            except OSError:
                pass
        if venv_python:
            candidates.append(("RapidOCR（由 PATH 的 rapidocr 反推）",
                               [venv_python, os.path.join(script_dir, "ocr_rapidocr.py")]))
    tesseract = shutil.which("tesseract")
    if tesseract:
        candidates.append(("Tesseract（PATH）", [tesseract]))

    # 隔离环境里的 RapidOCR：用环境变量点名，避免把某台机器的路径写进代码
    for venv in [p for p in (os.environ.get("VV_OCR_PYTHONS") or "").split(os.pathsep) if p]:
        if os.path.isfile(venv):
            candidates.append(("RapidOCR venv（VV_OCR_PYTHONS）",
                               [venv, os.path.join(script_dir, "ocr_rapidocr.py")]))

    win_ps = os.path.join(script_dir, "ocr_windows.ps1")
    if os.name == "nt" and os.path.isfile(win_ps) and shutil.which("powershell.exe"):
        candidates.append(("Windows 内置 OCR（零安装）",
                           ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", win_ps]))
    # 注意：Windows OCR 走 -File，图片路径要接在参数末尾；run_batch 正是这么做的。

    print("OCR 自检（图 %s）" % os.path.basename(probe_img))
    print("%-34s %-10s %s" % ("后端", "耗时", "识别结果"))
    print("-" * 78)

    usable = []
    for name, cmd in candidates:
        t0 = time.time()
        try:
            blocks = ocr.run_batch(cmd, [probe_img], timeout=120)
            dt = time.time() - t0
            text = ocr.text_of(blocks.get(probe_img, []), 0.0)
        except Exception as exc:
            print("%-34s %-10s %s" % (name, "失败", str(exc).replace("\n", " ")[:40]))
            continue
        hit = ("OCR" in text.upper()) or ("SELF" in text.upper())
        print("%-34s %-10s %s" % (name, "%.2fs" % dt,
                                  ("✓ " if hit else "✗ ") + (text[:36] or "(空)")))
        if hit:
            usable.append((name, cmd, dt))

    print("")
    if usable:
        # 选型按「够准」优先，不按「够快」优先：去重容错，但 find 要靠文字命中。
        order = {"--ocr-cmd": 0, "RapidOCR": 1, "Windows": 2, "Tesseract": 3}

        def rank(item):
            for key, val in order.items():
                if key in item[0]:
                    return val
            return 9

        best = sorted(usable, key=lambda x: (rank(x), x[2]))[0]
        fastest = min(usable, key=lambda x: x[2])
        print("可用 %d 个后端。推荐 %s（%.2fs/次）" % (len(usable), best[0], best[2]))
        print("建议命令：--ocr-cmd '" + json.dumps(best[1], ensure_ascii=False) + "'")
        if fastest[0] != best[0]:
            print("最快的是 %s（%.2fs/次）：只做文本去重够用，做关键词检索会漏（中文会认错字）"
                  % (fastest[0], fastest[2]))
    else:
        print("没有可用的 OCR 后端 —— 不影响出图，只是没有屏幕文字、没有检索、没有文本去重。")

    print("")
    print("缺的时候怎么装（不会自动执行，复制粘贴前请先看一眼体积）：")
    print("  · RapidOCR（推荐，CPU，模型随包）")
    print("      pip install rapidocr-onnxruntime      # 约 +200MB（opencv 126 / onnxruntime 52 / numpy 51）")
    print("      装完设 VV_OCR_PYTHONS=<该环境的 python.exe>")
    print("  · Windows 内置 OCR（零安装，Win10+，本机已有 zh-Hans-CN / en-US）")
    print("      无需安装，脚本已在 scripts/ocr_windows.ps1")
    print("  · Tesseract（要另装语言包，不推荐中文场景）")

    shutil.rmtree(tmpdir, ignore_errors=True)
    return 0 if usable else 1


def cmd_find(a) -> int:
    """在证据包里按关键词检索屏幕文字，输出命中的时间戳与原帧路径。"""
    path = os.path.abspath(a.out_dir)
    if os.path.isdir(path):
        path = os.path.join(path, "keyframes.json")
    if not os.path.isfile(path):
        print("找不到 keyframes.json：%s" % path, file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    base = os.path.dirname(path)
    kw = a.keyword.strip().lower()
    if not kw:
        print("关键词为空", file=sys.stderr)
        return 2
    hits = []
    for kf in doc.get("keyframes", []):
        text = (kf.get("text") or "")
        if kw in text.replace(" ", "").lower():
            hits.append(kf)
    if a.json:
        print(json.dumps(hits, ensure_ascii=False))
        return 0
    if not hits:
        print("没有命中。%s" % (
            "这个证据包没有 OCR 文本（跑 keyframes 时加 --ocr-cmd）。"
            if not any(kf.get("text") for kf in doc.get("keyframes", []))
            else "命中 0 处。"))
        return 1
    print("命中 %d 处：" % len(hits))
    for kf in hits:
        flag = "  [文本不可靠，需原分辨率核对]" if kf.get("text_degraded") else ""
        print("  %6.2fs  %s  %s%s" % (kf["t"], kf["frame"],
                                      (kf.get("text") or "")[:60], flag))
    return 0


def cmd_grab(a) -> int:
    out = dec.grab(a.video, a.at, os.path.abspath(a.out),
                   crop=_parse_crop(a.crop), zoom=a.zoom)
    print(out)
    return 0


def cmd_strip(a) -> int:
    out = dec.strip(a.video, a.t_from, a.t_to, a.fps, a.band,
                    os.path.abspath(a.out), cell_width=a.cell_width)
    print(out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="reel.py",
        description="帧证 evidence-reel：把视频压成证据包，只陈述画面，不下结论。")
    sub = p.add_subparsers(dest="cmd", required=True)

    q = sub.add_parser("probe", help="探测视频元数据")
    q.add_argument("video")
    q.add_argument("--json", action="store_true", help="单行 JSON 输出")
    q.set_defaults(func=cmd_probe)

    k = sub.add_parser("keyframes", help="抽关键帧 + 总览图 + keyframes.json")
    k.add_argument("video")
    k.add_argument("-o", "--out", required=True, help="输出目录（建议 帧证/<视频名>）")
    k.add_argument("--sample-fps", type=float, default=4.0, dest="sample_fps")
    k.add_argument("--sample-width", type=int, default=160, dest="sample_width")
    k.add_argument("--sensitivity", type=float, default=2.5,
                   help="全画面差的自适应倍数，召回不够就调大")
    k.add_argument("--thr-lo", type=float, default=0.008, dest="thr_lo")
    k.add_argument("--thr-hi", type=float, default=0.16, dest="thr_hi")
    k.add_argument("--thr-block-lo", type=float, default=0.015, dest="thr_block_lo")
    k.add_argument("--thr-block-hi", type=float, default=0.40, dest="thr_block_hi")
    k.add_argument("--settle", type=float, default=1.2,
                   help="事件内最多往后再走多少秒取帧（等动画停稳的上限）")
    k.add_argument("--min-gap", type=float, default=0.5, dest="min_gap")
    k.add_argument("--max-gap", type=float, default=4.0, dest="max_gap",
                   help="相邻关键帧最大间隔（秒），超过就在中段补帧，保证不漏镜头")
    k.add_argument("--max-frames", type=int, default=0, dest="max_frames",
                   help="关键帧上限，0=按时长自动（约 2.5 秒一帧，夹在 24~80）。"
                        "默认固定值会漏长视频的镜头")
    k.add_argument("--dedupe-area", type=float, default=0.0, dest="dedupe_area",
                   help="变化铺开面积低于此比例就并入上一帧，0=关闭（默认）。"
                        "实测收益有限且可能伤召回，理由见 docs/参数与调参.md")
    k.add_argument("--long-edge", type=int, default=1600, dest="long_edge")
    k.add_argument("--min-cell-width", type=int, default=320, dest="min_cell_width")
    k.add_argument("--range", default=None, dest="t_range",
                   help="只处理 A:B 这一段（秒）。长视频先粗档看结构，再对可疑区间局部加密")
    k.add_argument("--subs", default="auto", dest="subs",
                   help="字幕来源：auto（默认，内嵌文本轨优先）/ off / srt:路径")
    k.add_argument("--ocr-cmd", default=None, dest="ocr_cmd",
                   help="OCR 命令：接收 N 个图片路径，每图输出一行 JSON。"
                        "形如 \"[\\\"python.exe\\\",\\\"ocr_rapidocr.py\\\"]\" 或一行命令。"
                        "给了它才会把屏幕文字写进 keyframes.json")
    k.add_argument("--dedupe-text", action="store_true", dest="dedupe_text",
                   help="按 OCR 文本指纹去重：文字完全相同且画面变化面积 <0.5 就丢")
    k.add_argument("--ocr-degrade-below", type=float, default=0.60,
                   dest="ocr_degrade_below",
                   help="OCR 文本置信度低于此值标 text_degraded，且不跨该档判重")
    k.add_argument("--ocr-min-score", type=float, default=0.5, dest="ocr_min_score",
                   help="OCR 置信度下限，低于它不计入文本指纹")
    k.add_argument("--no-sheets", action="store_true", help="只出 JSON 与原帧")
    k.add_argument("--json", action="store_true", help="单行 JSON 摘要输出")
    k.set_defaults(func=cmd_keyframes)

    g = sub.add_parser("grab", help="取任意时间点原帧，可裁剪放大")
    g.add_argument("video")
    g.add_argument("--at", type=float, required=True, help="秒")
    g.add_argument("-o", "--out", required=True)
    g.add_argument("--crop", default=None, help="x,y,w,h（源像素坐标）")
    g.add_argument("--zoom", type=int, default=1, help="整数放大倍率")
    g.set_defaults(func=cmd_grab)

    s = sub.add_parser("strip", help="画面带窄条拼接（如底部字幕）")
    s.add_argument("video")
    s.add_argument("--from", type=float, required=True, dest="t_from")
    s.add_argument("--to", type=float, required=True, dest="t_to")
    s.add_argument("--fps", type=float, default=2.0)
    s.add_argument("--band", default="bottom:0.14",
                   help="bottom:0.14 / top:.. / middle:.. / full / x,y,w,h")
    s.add_argument("--cell-width", type=int, default=None, dest="cell_width")
    s.add_argument("-o", "--out", required=True)
    s.set_defaults(func=cmd_strip)

    ck = sub.add_parser("ocr-check", help="探测可用的 OCR 后端并实测速度；缺的只报价不安装")
    ck.add_argument("--ocr-cmd", default=None, dest="ocr_cmd")
    ck.set_defaults(func=cmd_ocr_check)

    fd = sub.add_parser("find", help="在证据包里按屏幕文字检索（需先带 --ocr-cmd 跑过）")
    fd.add_argument("out_dir", help="证据包目录，或直接给 keyframes.json")
    fd.add_argument("keyword")
    fd.add_argument("--json", action="store_true", help="输出 JSON 数组")
    fd.set_defaults(func=cmd_find)
    return p


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except dec.DecodeError as e:
        print("错误：%s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
