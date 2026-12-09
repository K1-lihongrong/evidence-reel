#!/usr/bin/env python3
"""reel_decode.py — ffmpeg/ffprobe 封装：探测、低分辨率抽样、原帧取证、条带。

设计约束：
  * 不硬编码本机路径。ffmpeg / ffprobe 依次从 $VV_FFMPEG / $VV_FFPROBE、PATH 取。
  * 只产证据，不下语义结论。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Iterable, Optional

import numpy as np


class DecodeError(RuntimeError):
    pass


def _tool(name: str) -> str:
    env = os.environ.get("VV_" + name.upper())
    if env and os.path.isfile(env):
        return env
    found = shutil.which(name)
    if found:
        return found
    exe = shutil.which(name + ".exe")
    if exe:
        return exe
    raise DecodeError(
        "找不到 %s。请把它放进 PATH，或设置环境变量 VV_%s 指向可执行文件。"
        % (name, name.upper())
    )


def ffmpeg() -> str:
    return _tool("ffmpeg")


def ffprobe() -> str:
    return _tool("ffprobe")


def _run(cmd: list[str], stdin_bytes: Optional[bytes] = None) -> bytes:
    p = subprocess.run(cmd, input=stdin_bytes, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    if p.returncode != 0:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()[-6:]
        raise DecodeError("%s 失败：\n%s" % (cmd[0], "\n".join(tail)))
    return p.stdout


def _ratio(s: str) -> float:
    try:
        if "/" in s:
            a, b = s.split("/", 1)
            b = float(b)
            return float(a) / b if b else 0.0
        return float(s)
    except Exception:
        return 0.0


@dataclass
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    rotation: int
    codec: str
    has_audio: bool
    audio_channels: int
    subtitle_streams: int
    bit_rate: int
    size: int
    # 每条字幕轨：{index, codec, lang, title, default}
    subtitle_tracks: list = field(default_factory=list)


def probe(path: str) -> MediaInfo:
    out = _run([ffprobe(), "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", path])
    data = json.loads(out.decode("utf-8", "replace"))
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    if v is None:
        raise DecodeError("没有视频流：%s" % path)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]

    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = 0
    for sd in v.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rot = int(float(sd["rotation"]))
            except Exception:
                rot = 0
    if not rot:
        try:
            rot = int(float((v.get("tags") or {}).get("rotate") or 0))
        except Exception:
            rot = 0
    if abs(rot) % 180 == 90:
        w, h = h, w

    fps = _ratio(v.get("avg_frame_rate") or "0/1") or _ratio(v.get("r_frame_rate") or "0/1")
    dur = float(fmt.get("duration") or v.get("duration") or 0.0)
    return MediaInfo(
        path=path,
        duration=dur,
        width=w,
        height=h,
        fps=fps,
        rotation=rot,
        codec=v.get("codec_name") or "",
        has_audio=a is not None,
        audio_channels=int((a or {}).get("channels") or 0),
        subtitle_streams=len(subs),
        bit_rate=int(fmt.get("bit_rate") or 0),
        size=int(fmt.get("size") or 0),
        subtitle_tracks=[
            {
                "index": int(s.get("index", i)),
                "codec": (s.get("codec_name") or "").lower(),
                "lang": ((s.get("tags") or {}).get("language") or "").lower(),
                "title": (s.get("tags") or {}).get("title") or "",
                "default": bool((s.get("disposition") or {}).get("default")),
            }
            for i, s in enumerate(subs)
        ],
    )


def _scale_h(width: int, src_w: int, src_h: int) -> int:
    """ffmpeg scale=W:-2 的实际高度：按比例取整并保证偶数。"""
    h = int(round(width * src_h / max(1, src_w) / 2.0)) * 2
    return max(2, h)


def sample_small(path: str, fps: float, width: int,
                 start: float = 0.0, duration: float | None = None) -> tuple[np.ndarray, float]:
    """按 fps 抽帧并缩到 width 宽，返回 (n,h,w,3) uint8 与抽样 fps。

    输出高度由源宽高比直接算出（见 _scale_h），不再从字节数反推。
    """
    info = probe(path)
    out_h = _scale_h(width, info.width, info.height)
    vf = "fps=%s,scale=%d:%d:flags=area" % (_num(fps), width, out_h)
    cmd = [ffmpeg(), "-v", "error", "-nostdin"]
    if start and start > 0:
        cmd += ["-ss", "%.3f" % start]
    cmd += ["-i", path]
    if duration and duration > 0:
        cmd += ["-t", "%.3f" % duration]
    cmd += ["-an", "-sn", "-dn", "-vf", vf, "-pix_fmt", "rgb24",
            "-f", "rawvideo", "-"]
    raw = _run(cmd)
    return _to_array(raw, width, out_h), fps


def _num(x: float) -> str:
    s = "%g" % float(x)
    return s


def _to_array(raw: bytes, width: int, height: int) -> np.ndarray:
    """把 rawvideo 字节流还原成 (n,h,w,3)。宽高必须由调用方显式给出。"""
    if not raw:
        raise DecodeError("ffmpeg 没有输出任何帧")
    frame = width * height * 3
    if len(raw) % frame:
        raise DecodeError(
            "帧字节数 %d 不是 %dx%d×3 的整数倍，缩放参数与实际输出不一致"
            % (len(raw), width, height))
    n = len(raw) // frame
    return np.frombuffer(raw, dtype=np.uint8).reshape(n, height, width, 3)


def grab(path: str, t: float, out: str, crop: Optional[tuple[int, int, int, int]] = None,
         zoom: int = 1, quality: int = 2) -> str:
    """取任意时间点的原分辨率单帧（精确 seek）。crop=(x,y,w,h)，zoom 为整数放大倍率。"""
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    t = max(0.0, float(t))
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-ss", "%.3f" % t, "-i", path,
           "-frames:v", "1", "-an", "-sn", "-dn"]
    vf = []
    if crop:
        x, y, w, h = crop
        vf.append("crop=%d:%d:%d:%d" % (max(1, w), max(1, h), max(0, x), max(0, y)))
    if zoom and zoom > 1:
        vf.append("scale=iw*%d:ih*%d:flags=lanczos" % (zoom, zoom))
    if vf:
        cmd += ["-vf", ",".join(vf)]
    cmd += ["-q:v", str(quality), "-update", "1", out]
    _run(cmd)
    if not os.path.isfile(out):
        raise DecodeError("没取到帧：%s @ %.2fs" % (path, t))
    return out


def strip(path: str, t0: float, t1: float, fps: float, band: str, out: str,
          cell_width: Optional[int] = None, label_h: int = 18) -> str:
    """把 [t0,t1) 内每条画面带（如底部字幕区）裁成窄条，纵向拼接成一张条纹图。

    band 形如 "bottom:0.14"、"top:0.10"、"middle:0.2"、"full"，或 "x,y,w,h" 像素。
    时间戳印在每条的左上角。
    """
    from PIL import Image, ImageDraw, ImageFont

    info = probe(path)
    dur = max(0.0, min(t1, info.duration) - t0)
    if dur <= 0:
        raise DecodeError("时间区间为空")
    cw = int(cell_width) if cell_width else min(960, info.width)

    if band == "full":
        box = (0, 0, info.width, info.height)
    elif band.startswith("bottom:"):
        frac = float(band.split(":", 1)[1])
        hh = int(round(info.height * frac))
        box = (0, info.height - hh, info.width, hh)
    elif band.startswith("top:"):
        frac = float(band.split(":", 1)[1])
        hh = int(round(info.height * frac))
        box = (0, 0, info.width, hh)
    elif band.startswith("middle:"):
        frac = float(band.split(":", 1)[1])
        hh = int(round(info.height * frac))
        box = (0, (info.height - hh) // 2, info.width, hh)
    else:
        parts = [int(p) for p in band.split(",")]
        if len(parts) != 4:
            raise DecodeError("band 需为 bottom:0.14 / top:.. / middle:.. / full / x,y,w,h")
        box = tuple(parts)  # type: ignore[assignment]

    bw, bh = max(2, box[2]), max(2, box[3])
    out_h = _scale_h(cw, bw, bh)
    vf = "fps=%s,crop=%d:%d:%d:%d,scale=%d:%d:flags=lanczos" % (
        _num(fps), bw, bh, max(0, box[0]), max(0, box[1]), cw, out_h)
    raw = _run([ffmpeg(), "-v", "error", "-nostdin", "-ss", "%.3f" % t0,
                "-t", "%.3f" % dur, "-i", path, "-an", "-sn", "-dn",
                "-vf", vf, "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    arr = _to_array(raw, cw, out_h)
    n, h = arr.shape[0], arr.shape[1]

    try:
        font = ImageFont.load_default(size=13)
    except TypeError:
        font = ImageFont.load_default()

    sheet = Image.new("RGB", (cw, n * (h + label_h)), (248, 248, 248))
    d = ImageDraw.Draw(sheet)
    for i in range(n):
        t = t0 + i / float(fps)
        img = Image.fromarray(arr[i], "RGB")
        y = i * (h + label_h)
        sheet.paste(img, (0, y + label_h))
        d.text((3, y + 2), "%6.2fs" % t, fill=(20, 20, 20), font=font)
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    sheet.save(out, quality=92)
    return out


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, path = argv[1], argv[2]
    if cmd == "probe":
        print(json.dumps(probe(path).__dict__, ensure_ascii=False, indent=2))
        return 0
    print("未知子命令：%s" % cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
