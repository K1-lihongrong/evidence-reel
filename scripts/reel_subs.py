#!/usr/bin/env python3
"""reel_subs.py — 字幕优先：内嵌文本轨与外挂 SRT。

为什么先看字幕再谈 OCR：字幕是精确到毫秒的现成文本，OCR 是把像素猜成字。
课程录播、B 站下载常带字幕轨，此时跑 OCR 是白花时间、还更不准。

两条硬规矩：
  * 位图字幕轨（PGS / VobSub）不解、不冒充文本 —— 标 kind:bitmap 并回落 OCR。
  * 显式 --subs srt:路径 打不开就报错退出，不静默回落（用户点名要的东西不能装作没给）。
"""
from __future__ import annotations

import re

# 文本型字幕轨的 codec 名（ffprobe 的 codec_name）
TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}
# 位图型：图片帧，解出来不能当文本用
BITMAP_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}

ASS_TAG = re.compile(r"\{[^}]*\}")
HTML_TAG = re.compile(r"<[^>]*>")
WS = re.compile(r"\s+")
TIME = re.compile(
    r"(\d+):(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?\s*-->\s*"
    r"(\d+):(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?")


def pick_text_stream(tracks: list[dict]) -> dict | None:
    """从 probe 的字幕轨里挑第一条文本轨；优先 disposition.default。"""
    usable = [t for t in tracks if t.get("codec") in TEXT_CODECS]
    if not usable:
        return None
    for t in usable:
        if t.get("default"):
            return t
    return usable[0]


def has_only_bitmap(tracks: list[dict]) -> bool:
    return bool(tracks) and all(t.get("codec") in BITMAP_CODECS for t in tracks)


def _secs(h, m, s, frac) -> float:
    v = int(h) * 3600 + int(m) * 60 + int(s)
    if frac:
        v += int(frac.ljust(3, "0")[:3]) / 1000.0
    return float(v)


def clean(text: str) -> str:
    """去掉 ASS 位置标签与 HTML，压平空白。"""
    t = ASS_TAG.sub("", text)
    t = HTML_TAG.sub("", t)
    return WS.sub(" ", t).strip()


def parse_srt(raw: str) -> list[dict]:
    """SRT/VTT 文本 -> [{start, end, text}]，按开始时间排序。

    容错：BOM、CRLF、缺序号、点号毫秒、时间行后的坐标字段。
    """
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    cues: list[dict] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line == "" or line.upper() == "WEBVTT":
            i += 1
            continue
        m = TIME.search(line)
        if not m:
            i += 1
            continue
        start = _secs(*m.group(1, 2, 3, 4))
        end = _secs(*m.group(5, 6, 7, 8))
        i += 1
        buf = []
        while i < len(lines) and lines[i].strip() != "":
            if TIME.search(lines[i]):
                break
            buf.append(lines[i])
            i += 1
        body = clean(" ".join(buf))
        if body and end >= start:
            cues.append({"start": start, "end": end, "text": body})
    cues.sort(key=lambda c: (c["start"], c["end"]))
    return cues


def load_srt_file(path: str) -> list[dict]:
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return parse_srt(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return parse_srt(raw.decode("utf-8", "replace"))


def text_at(cues: list[dict], t: float, window: float = 1.0) -> str | None:
    """取覆盖 t 的字幕；没有就取 ±window 内最近的一条，再没有返回 None。

    等距离时（上一句刚结束、下一句刚要开始）取先出现的那条：那一刻屏幕更可能
    还是它。取证宁可按"已经显示过的"算，不按"即将出现的"算。
    """
    if not cues:
        return None
    hit = [c for c in cues if c["start"] <= t <= c["end"]]
    if hit:
        # 同一时刻多条（双语）取最短那条，通常是正文
        return min(hit, key=lambda c: len(c["text"]))["text"]
    near = [c for c in cues if c["start"] - window <= t <= c["end"] + window]
    if not near:
        return None
    best = min(near, key=lambda c: min(abs(c["start"] - t), abs(c["end"] - t)))
    return best["text"]


def coverage(cues: list[dict], times: list[float], window: float = 1.0) -> float:
    if not times:
        return 0.0
    n = sum(1 for t in times if text_at(cues, t, window) is not None)
    return n / len(times)


def extract_embedded(path: str, stream_index: int, decode_mod):
    """用 ffmpeg 把内嵌字幕轨转成 SRT 再解析（不落盘）。"""
    cmd = [decode_mod.ffmpeg(), "-v", "error", "-i", path,
           "-map", "0:%d" % int(stream_index), "-f", "srt", "-"]
    raw = decode_mod._run(cmd)
    return parse_srt(raw.decode("utf-8", "replace"))
