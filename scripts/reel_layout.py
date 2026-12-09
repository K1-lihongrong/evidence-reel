#!/usr/bin/env python3
"""reel_layout.py — 总览图排版：按画幅自动算每张几格、几列几行。

关键约束（读图工具会把整张图压到长边约 1568px）：
  每格最终能吃到的像素只由「一格在一张图里占多大比例」决定，跟把图做多大无关。
  所以唯一正确的做法是：先定长边上限，再反推一格能有多宽，格数不够就多分几张。
  竖屏 9:16 的视频如果硬套横屏的 3 列 4 行，长边会变成高度，整张图被压到 40%，
  每格只剩 200 多像素，屏幕大字全糊 —— 这是本模块存在的理由。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

LABEL_H = 20
GAP = 10


@dataclass
class Plan:
    cols: int
    rows: int
    cell_w: int
    cell_h: int
    sheet_w: int
    sheet_h: int
    per_sheet: int

    @property
    def long_edge(self) -> int:
        return max(self.sheet_w, self.sheet_h)


def plan_layout(count: int, aspect: float, long_edge: int = 1600,
                min_cell_w: int = 320, label_h: int = LABEL_H,
                gap: int = GAP) -> Plan:
    """aspect = 高/宽。返回在 long_edge 与最小格宽约束下、单张格数尽量多的排版。"""
    count = max(1, count)
    aspect = max(0.05, float(aspect))

    # 单张最多能放几格：以最小格宽为下限反推
    best = None
    for cols in range(1, count + 1):
        rows = int(math.ceil(count / cols))
        by_w = (long_edge - (cols + 1) * gap) / cols
        by_h = (long_edge - rows * (label_h + gap) - gap) / (rows * aspect)
        cell_w = min(by_w, by_h)
        if cell_w < 1:
            continue
        if best is None or cell_w > best[2]:
            best = (cols, rows, cell_w)
    if best is None:
        best = (1, count, max(1, long_edge // 2))
    cols, rows, cell_w = best
    cell_w = int(max(min_cell_w, cell_w))
    # 格宽放大后可能撑破长边，按比例回退
    while True:
        cell_h = int(round(cell_w * aspect))
        sw = (cols + 1) * gap + cols * cell_w
        sh = gap + rows * (cell_h + label_h + gap)
        if max(sw, sh) <= long_edge or cell_w <= min_cell_w:
            break
        cell_w = int(cell_w * 0.96)
    per_sheet = max(1, min(cols * rows, count))
    return Plan(cols=cols, rows=rows, cell_w=cell_w, cell_h=int(round(cell_w * aspect)),
                sheet_w=(cols + 1) * gap + cols * cell_w,
                sheet_h=gap + rows * (int(round(cell_w * aspect)) + label_h + gap),
                per_sheet=per_sheet)


def _font():
    try:
        return ImageFont.load_default(size=14)
    except TypeError:
        return ImageFont.load_default()


def compose(cells: list[tuple[Image.Image, str]], plan: Plan,
            bg: tuple[int, int, int] = (246, 246, 244)) -> Image.Image:
    sheet = Image.new("RGB", (plan.sheet_w, plan.sheet_h), bg)
    d = ImageDraw.Draw(sheet)
    font = _font()
    slot_h = plan.cell_h + LABEL_H
    for i, (img, label) in enumerate(cells):
        r, c = divmod(i, plan.cols)
        x = GAP + c * (plan.cell_w + GAP)
        y = GAP + r * (slot_h + GAP)
        im = img.convert("RGB")
        if im.size != (plan.cell_w, plan.cell_h):
            im = im.resize((plan.cell_w, plan.cell_h), Image.LANCZOS)
        sheet.paste(im, (x, y))
        d.rectangle([x - 1, y - 1, x + plan.cell_w, y + plan.cell_h], outline=(190, 190, 186))
        tw = d.textlength(label, font=font)
        d.text((x + (plan.cell_w - tw) / 2, y + plan.cell_h + 3), label,
               fill=(60, 60, 60), font=font)
    return sheet
