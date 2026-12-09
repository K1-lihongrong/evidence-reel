#!/usr/bin/env python3
"""reel_diff.py — 画面变化度量与关键帧选取（不含任何语义判断）。

两路检测同时用于判定「这一帧变了」：
  1. 全画面平均差  mean |F(t) - F(t-1)|
  2. 8x8 分块均值差的最大值  —— 抓住只占画面一角的变化（角标、进度条、字幕一行）

自适应阈值： thr = clamp(median(diff) * sensitivity, lo, hi)
  静止画面里 median 极小，阈值被 lo 托住，噪点不骗帧；
  全程乱动的画面 median 大，阈值随之抬高，避免满屏关键帧。

选帧用「等动画停稳」：变化连续发生时不下手，等到连续 settle 帧回到阈值以下，
取那一帧（动作已定、没有残影），而不是变化发生的第一帧（通常是转场中间态）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

BLOCK = 8


@dataclass
class DiffResult:
    mean: np.ndarray        # (n-1,) 全画面平均差
    block: np.ndarray       # (n-1,) 分块均值差的最大值
    thr: float
    thr_block: float
    median: float
    changed: np.ndarray     # (n-1,) bool


@dataclass
class Selection:
    indices: list[int] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    threshold: float = 0.0
    block_threshold: float = 0.0
    median: float = 0.0
    change_count: int = 0
    escalated: bool = False


def _block_max(d: np.ndarray) -> np.ndarray:
    """d: (n,h,w) int16 绝对差 -> (n,) 每帧最烈的块均差。"""
    n, h, w = d.shape
    bh, bw = h // BLOCK, w // BLOCK
    if bh < 1 or bw < 1:
        return d.reshape(n, -1).max(axis=1).astype(np.float32) / 255.0
    dd = d[:, :bh * BLOCK, :bw * BLOCK].astype(np.float32)
    pooled = dd.reshape(n, bh, BLOCK, bw, BLOCK).mean(axis=(2, 4))
    return pooled.reshape(n, -1).max(axis=1) / 255.0


def measure(frames: np.ndarray, sensitivity: float = 3.0,
            lo: float = 0.008, hi: float = 0.08,
            block_ratio: float = 1.6) -> DiffResult:
    if frames.ndim != 4 or frames.shape[0] < 2:
        raise ValueError("需要至少 2 帧")
    f = frames.astype(np.int16)
    d = np.abs(f[1:] - f[:-1])                       # (n-1,h,w,3)
    mean = d.mean(axis=(1, 2, 3)).astype(np.float32) / 255.0
    block = _block_max(d.mean(axis=3))
    med = float(np.median(mean))
    thr = float(np.clip(med * sensitivity, lo, hi))
    thr_block = float(np.clip(thr * block_ratio, lo * 1.5, hi * 2.0))
    changed = (mean > thr) | (block > thr_block)
    return DiffResult(mean=mean, block=block, thr=thr, thr_block=thr_block,
                      median=med, changed=changed)


def select(res: DiffResult, fps: float, duration: float,
           settle: int = 2, min_gap: float = 0.8,
           max_frames: int = 24, start_index: int = 0) -> Selection:
    """从「变化掩码」里选出稳定帧的下标（对应原始抽样序列）。"""
    changed = res.changed
    n = len(changed) + 1
    picks: list[tuple[int, float]] = []

    def push(i: int) -> None:
        if i < 0 or i >= n:
            return
        t = i / fps
        if picks and t - picks[-1][0] / fps < min_gap:
            # 太近：保留差值得分更高的那个
            if float(res.mean[min(i, len(res.mean) - 1)]) > picks[-1][1]:
                picks[-1] = (i, float(res.mean[min(i, len(res.mean) - 1)]))
            return
        picks.append((i, float(res.mean[min(i, len(res.mean) - 1)])))

    push(start_index)
    i = 0
    while i < len(changed):
        if not changed[i]:
            i += 1
            continue
        # 正在变化：一直往前走，直到连续 settle 帧回到阈值以下
        quiet = 0
        j = i
        while j < len(changed) and quiet < settle:
            quiet = 0 if changed[j] else quiet + 1
            j += 1
        # 稳定帧位置：j-1 之前都已静止；取第一个静止帧，避免落在过渡里
        pick = min(j - quiet, n - 1) if quiet >= settle else n - 1
        push(pick)
        i = max(j, i + 1)

    if not picks:
        mid = min(n - 1, int(round(duration * fps / 2)))
        push(mid)
    if picks[-1][0] < n - 1 and (n - 1) / fps - picks[-1][0] / fps >= min_gap:
        push(n - 1)

    picks.sort(key=lambda p: p[0])

    escalated = False
    while len(picks) > max_frames:
        escalated = True
        # 关键帧太多：只保留得分最高的那些，再按时间排序
        keep = sorted(sorted(picks, key=lambda p: -p[1])[:max_frames], key=lambda p: p[0])
        if len(keep) == len(picks):
            break
        picks = keep

    return Selection(
        indices=[p[0] for p in picks],
        scores=[round(p[1], 6) for p in picks],
        threshold=res.thr,
        block_threshold=res.thr_block,
        median=res.median,
        change_count=int(res.changed.sum()),
        escalated=escalated,
    )
