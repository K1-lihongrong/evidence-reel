#!/usr/bin/env python3
"""reel_layout.py — 总览图排版：按画幅自动算每张几格、几列几行。

关键约束（读图工具会把整张图压到长边约 1568px）：
  每格最终能吃到的像素只由「一格在一张图里占多大比例」决定，跟把图做多大无关。
  所以唯一正确的做法是：先定长边上限，再反推一格能有多宽，格数不够就多分几张。

竖屏 9:16 如果硬套横屏的 3 列 4 行，长边会变成高度，整张图被压到 40%，
每格只剩 200 多像素，屏幕大字全糊 —— 这是本模块存在的理由。

算法：把「每张几格」当变量搜。对每个 per_sheet 枚举列数，取该 per_sheet 下
格最宽的合法方案；per_sheet 增大到格宽低于下限就停，取满足下限的最大 per_sheet。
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
    """aspect = 高/宽。返回单张总览图的排版。"""
    count = max(1, int(count))
    aspect = max(0.05, float(aspect))

    def best_for(per: int):
        """该 per_sheet 下格最宽的 (cols, rows, cell_w)。"""
        best = None
        for cols in range(1, per + 1):
            rows = int(math.ceil(per / float(cols)))
            by_w = (long_edge - (cols + 1) * gap) / float(cols)
            by_h = (long_edge - rows * (label_h + gap) - gap) / float(rows * aspect)
            w = min(by_w, by_h)
            if best is None or w > best[2]:
                best = (cols, rows, w)
        return best

    chosen = (1, 1, 1, max(1, long_edge // 2))
    for per in range(1, count + 1):
        cols, rows, w = best_for(per)
        if w < min_cell_w:
            break
        chosen = (per, cols, rows, int(math.floor(w)))
    per, cols, rows, cell_w = chosen

    cell_h = max(1, int(round(cell_w * aspect)))
    # 取整可能把长边顶破一两像素，回退到硬上限内
    while (cols + 1) * gap + cols * cell_w > long_edge or \
            gap + rows * (cell_h + label_h + gap) > long_edge:
        if cell_w <= min_cell_w:
            break
        cell_w -= max(1, int(cell_w * 0.02))
        cell_h = max(1, int(round(cell_w * aspect)))
    if (cols + 1) * gap + cols * cell_w > long_edge or \
            gap + rows * (cell_h + label_h + gap) > long_edge:
        # 连下限都放不下：退成每张一格
        per = 1
        cols = 1
        rows = 1
        cell_w = max(64, long_edge - 2 * gap)
        cell_h = max(1, int(round(cell_w * aspect)))

    return Plan(cols=cols, rows=rows, cell_w=cell_w, cell_h=cell_h,
                sheet_w=(cols + 1) * gap + cols * cell_w,
                sheet_h=gap + rows * (cell_h + label_h + gap),
                per_sheet=per)


def _font():
    try:
        return ImageFont.load_default(size=14)
    except TypeError:
        return ImageFont.load_default()


def compose(cells: list[tuple[Image.Image, str]], plan: Plan,
            bg: tuple[int, int, int] = (246, 246, 244)) -> Image.Image:
    """按 plan 拼一张总览图；画布高度按实际用到的行数收，不留空白。"""
    rows_used = max(1, int(math.ceil(len(cells) / float(plan.cols)))) if cells else 1
    height = GAP + rows_used * (plan.cell_h + LABEL_H + GAP)
    sheet = Image.new("RGB", (plan.sheet_w, height), bg)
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
        d.rectangle([x - 1, y - 1, x + plan.cell_w, y + plan.cell_h],
                    outline=(190, 190, 186))
        tw = d.textlength(label, font=font)
        d.text((x + (plan.cell_w - tw) / 2, y + plan.cell_h + 3), label,
               fill=(60, 60, 60), font=font)
    return sheet
