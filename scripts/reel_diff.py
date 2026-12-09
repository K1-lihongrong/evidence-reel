#!/usr/bin/env python3
"""reel_diff.py — 画面变化度量与关键帧选取（不含任何语义判断）。

两路检测，判「这一帧变了」：
  1. 全画面平均差  mean |F(t) - F(t-1)|         —— 抓整屏切换
  2. 强变化块占比  8x8 分块里均值差 > 0.20 的比例 —— 抓只占一角的角标/字幕行

第 2 路原本写成「分块差的最大值」，实测在带颗粒/动效的片子里会被极值统计带满
（700 个块里总有一块在动），87% 的相邻帧都被判成「变了」，选帧直接失效。
改成「面积占比」后同一批片子回落到 20%~35%，与镜头数吻合 —— 这是本模块最重要的一处修正。

自适应阈值（两路各自按自己的中位数算，且各有自己的夹逼区间）：
    thr = clamp(median(mean) * sensitivity, lo, hi)          # 全画面差
    brt = clamp(median(block_ratio) * sensitivity, lo_block, hi_block)
两路共用一套夹逼区间会被同时夹死 —— 实测 sensitivity 调到 6.0 也毫无作用，
因为 mean 撞 hi、block 撞 lo_block。分开之后 sensitivity 才是真的旋钮。

抽样率不是越高越好：实测 10fps 反而帧数更多（相邻帧差被摊薄 → 中位数下降 →
阈值降低 → 事件变多）。默认 4fps。

选帧分三步，缺一不可：
  1. 事件选帧：把连续「变了」的帧并成一个事件，取事件结束后的第一帧（动作已定、
     没有残影），但最多只往事件里走 settle 秒，避免长运动把选帧拖到片尾。
  2. 间隔补帧：任何相邻两帧间隔超过 max_gap 秒，就在这段的「中段」取变化最烈的
     一帧补上。只按变化强度补会补到镜头入口的转场里，所以必须限制在中段 ——
     这一步是覆盖率（不遗漏镜头）的保证。
  3. 均匀裁剪：仍超过 max_frames 就按时间均匀抽取，保留首末帧。宁可少几帧，
     也不能靠「留变化最猛的」把中间整段丢掉。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

BLOCK = 8
STRONG_BLOCK = 0.20   # 分块均值差超过这个值，认为该块「确实变了」
BLOCK_WEIGHT = 0.2    # 面积占比并入打分时的权重


@dataclass
class DiffResult:
    mean: np.ndarray        # (n-1,) 全画面平均差
    block: np.ndarray       # (n-1,) 强变化块占比
    score: np.ndarray       # (n-1,) mean + block*BLOCK_WEIGHT
    thr: float
    thr_block: float
    median: float
    median_block: float
    changed: np.ndarray     # (n-1,) bool


@dataclass
class Selection:
    indices: list[int] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    threshold: float = 0.0
    block_threshold: float = 0.0
    median: float = 0.0
    median_block: float = 0.0
    change_count: int = 0
    event_count: int = 0
    gap_filled: int = 0
    deduped: int = 0
    escalated: bool = False
    degenerate: bool = False
    limits: list[dict] = field(default_factory=list)


def block_ratio(diff: np.ndarray) -> np.ndarray:
    """diff: (n,h,w,3) 绝对差 -> (n,) 每帧「强变化块占比」0~1。"""
    n, h, w, c = diff.shape
    bh, bw = h // BLOCK, w // BLOCK
    if bh < 1 or bw < 1:
        return (diff.mean(axis=(1, 2, 3)) > STRONG_BLOCK).astype(np.float32)
    x = diff[:, :bh * BLOCK, :bw * BLOCK, :].reshape(n, bh, BLOCK, bw, BLOCK, c)
    per_block = x.mean(axis=(2, 4, 5))                     # (n,bh,bw)
    return (per_block > STRONG_BLOCK).mean(axis=(1, 2)).astype(np.float32)


def measure(frames: np.ndarray, sensitivity: float = 2.5,
            lo: float = 0.008, hi: float = 0.16,
            lo_block: float = 0.015, hi_block: float = 0.40) -> DiffResult:
    if frames.ndim != 4 or frames.shape[0] < 2:
        raise ValueError("需要至少 2 帧")
    diff = np.abs(frames[1:].astype(np.int16) - frames[:-1].astype(np.int16))
    mean = diff.mean(axis=(1, 2, 3)).astype(np.float32) / 255.0
    block = block_ratio(diff.astype(np.float32) / 255.0)
    score = mean + block * BLOCK_WEIGHT

    med = float(np.median(mean))
    med_b = float(np.median(block))
    # 两路各按自己的中位数自适应。共用一个阈值会把两路夹死：
    # 实测 mean 的 hi 与 block 的 lo 同时成为瓶颈，sensitivity 调到 6.0 也毫无作用。
    thr = float(np.clip(med * sensitivity, lo, hi))
    thr_block = float(np.clip(med_b * sensitivity, lo_block, hi_block))
    changed = (mean > thr) | (block > thr_block)
    return DiffResult(mean=mean, block=block, score=score, thr=thr,
                      thr_block=thr_block, median=med, median_block=med_b,
                      changed=changed)


def _events(changed: np.ndarray, merge_gap: int = 2) -> list[tuple[int, int]]:
    idx = np.flatnonzero(changed)
    if len(idx) == 0:
        return []
    events = []
    s = e = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - e <= merge_gap:
            e = i
        else:
            events.append((s, e))
            s = e = i
    events.append((s, e))
    return events


def area_ratio(a: np.ndarray, b: np.ndarray, thr: float = STRONG_BLOCK) -> float:
    """两帧之间「强变化块」占多大比例（0~1）。整体重绘接近 1，局部动作只有零点几。"""
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).astype(np.float32) / 255.0
    r = block_ratio(d[None, ...])
    return float(r[0])


def dedupe_by_area(picks: list[int], frames: np.ndarray, fps: float,
                   min_area: float = 0.10) -> tuple[list[int], int]:
    """变化铺开的面积太小，就认为「信息没变」，丢掉后一帧。

    这是零依赖的近似：真正的「信息」是屏幕上的文字，比较像素只能近似。
    实测能去掉 ratio 0.05~0.10 的近乎重复帧（同一张卡、讲者只是动了一下），
    去不掉 ratio 0.15~0.3 的（同一张卡但人物动作大）—— 那要靠 OCR 比文本。
    """
    if min_area <= 0 or len(picks) < 2:
        return list(picks), 0
    out = [picks[0]]
    dropped = 0
    for p in picks[1:]:
        if area_ratio(frames[out[-1]], frames[p]) < min_area:
            dropped += 1
            continue
        out.append(p)
    return out, dropped


def _dedupe(picks: list[int], fps: float, min_gap: float) -> list[int]:
    out: list[int] = []
    for p in sorted(set(picks)):
        if out and (p - out[-1]) / fps < min_gap:
            continue
        out.append(p)
    return out


def _fill(picks: list[int], score: np.ndarray, fps: float, n: int,
          max_gap: float, min_gap: float,
          center: float) -> tuple[list[int], int, int]:
    """相邻帧间隔超过 max_gap 就在这段中段补一帧。

    返回 (picks, 补了几帧, 有几个空洞补不进去)。
    第三个数字是诚实的：补不进去通常是因为候选帧离两端不足 min_gap。
    空洞留在那儿就是覆盖缺口，不能装作补过了。
    """
    out = list(picks)
    mg = max_gap * fps
    added = 0
    blocked = 0
    i = 0
    while i < len(out) - 1:
        a, b = out[i], out[i + 1]
        if b - a > mg:
            margin = int(round((b - a) * center))
            lo = a + max(1, margin)
            hi = b - max(1, margin)
            if hi <= lo:
                lo, hi = a + 1, b
            seg = score[lo:hi]
            k = lo + int(np.argmax(seg)) if len(seg) else (a + b) // 2
            if (k - out[i]) / fps >= min_gap and (out[i + 1] - k) / fps >= min_gap:
                out.insert(i + 1, k)
                added += 1
                continue
            blocked += 1
        i += 1
    if not out or out[0] > mg:
        out.insert(0, 0)
        added += 1
    if n - 1 - out[-1] > mg:
        out.append(n - 1)
        added += 1
    return sorted(set(out)), added, blocked


def limit_reasons(*, wanted: int, kept: int, max_frames: int,
                  unpatched_gaps: int = 0,
                  max_gap: float = 0.0) -> list[dict]:
    """把「被裁了」说清楚：哪一条限制、想要多少、留下多少、下一步该动什么。

    只是布尔量的话，调用方不知道该调 --max-frames 还是换 --range —— 实测 627 秒
    口播片出 292 个变化点被裁到 96 帧，旧版只给一个 escalated:true，等于没说。
    """
    out: list[dict] = []
    if wanted > kept:
        out.append({
            "reason": "max_frames",
            "wanted": int(wanted),
            "kept": int(kept),
            "limit": int(max_frames),
            "fix": "用 --range A:B 分段加密，或调大 --max-frames",
        })
    if unpatched_gaps:
        out.append({
            "reason": "min_gap",
            "gaps": int(unpatched_gaps),
            "max_gap": float(max_gap),
            "fix": "这些间隔因 --min-gap 补不进帧；在意覆盖率就调小 --min-gap",
        })
    return out


def same_card(ratio: float, same_text: bool, both_blank: bool,
              both_shaky: bool = False) -> bool:
    """两帧是不是「同一张卡」—— 该不该并掉后一帧。

    ratio 是强变化块占比。三条规则，优先级从上到下：
      1. 文字相同且不都不可靠：画面变动不大就并（同一张卡、讲者在动）
      2. 文字相同但两边都认不准：相同的乱码不算证据，必须画面几乎没变
      3. 都没字：口播/空镜，只靠面积闸
    """
    if same_text:
        return ratio < (0.25 if both_shaky else 0.5)
    if both_blank:
        return ratio < 0.25
    return False


def _trim_even(picks: list[int], k: int) -> list[int]:
    """按时间均匀裁剪到 k 个，保留首末。"""
    if len(picks) <= k:
        return picks
    idx = np.linspace(0, len(picks) - 1, k)
    keep = sorted({picks[int(round(i))] for i in idx})
    return keep


def select(res: DiffResult, fps: float, duration: float,
           settle: float = 1.2, min_gap: float = 0.5,
           max_gap: float = 4.0, max_frames: int = 32,
           center: float = 0.35,
           frames: np.ndarray | None = None,
           dedupe_area: float = 0.0) -> Selection:
    """从变化序列里选出关键帧下标（对应原始抽样序列）。"""
    n = len(res.changed) + 1
    events = _events(res.changed)
    cap = max(1, int(round(settle * fps)))

    picks = [min(n - 1, min(e + 1, s + cap)) for s, e in events]
    picks = _dedupe(picks, fps, min_gap)
    if frames is not None:
        picks, dropped = dedupe_by_area(picks, frames, fps, min_area=dedupe_area)
    else:
        dropped = 0
    # 补帧放在去重之后：去重可能把某个镜头唯一的帧删掉，靠 max_gap 再补回来。
    picks, added, unpatched = _fill(picks, res.score, fps, n, max_gap, min_gap, center)

    wanted = len(picks)
    if wanted > max_frames:
        picks = _trim_even(picks, max_frames)
    limits = limit_reasons(wanted=wanted, kept=len(picks), max_frames=max_frames,
                           unpatched_gaps=unpatched, max_gap=max_gap)
    # 过渡字段：v1.2 移除，调用方应改读 limits
    escalated = any(l["reason"] == "max_frames" for l in limits)

    safe = [min(p, len(res.score) - 1) for p in picks]
    return Selection(
        indices=picks,
        scores=[round(float(res.score[s]), 6) for s in safe],
        threshold=round(res.thr, 6),
        block_threshold=round(res.thr_block, 6),
        median=round(res.median, 6),
        median_block=round(res.median_block, 6),
        change_count=int(res.changed.sum()),
        event_count=len(events),
        gap_filled=int(added),
        deduped=int(dropped),
        escalated=escalated,
        degenerate=len(picks) == 0,
        limits=limits,
    )
