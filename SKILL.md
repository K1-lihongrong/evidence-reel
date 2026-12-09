---
name: evidence-reel
description: "视频取证：把视频或 GIF 压成关键帧总览图 + 带时间戳的原帧 + JSON，并能对任意时间点取原分辨率画面核对屏幕文字。用户发来视频/GIF、要求分析或总结视频画面、问画面里写了什么、核对视频里的数字日期字幕时，先跑本技能取证再回答。_Extract keyframes into contact sheets with timestamped original frames and JSON; grab any timestamp at full resolution to verify on-screen text."
agent_created: true
---

# 帧证 · evidence-reel

把视频压成证据包：**总览图负责定位，原帧负责读准**。只产证据，不下结论。

## 什么时候必须用

- 用户发来视频/GIF（附件、路径、@ 引用都算），无论有没有明说要分析；
- 要总结/描述视频画面、问「这视频讲了什么」「画面里有什么」；
- 要核对屏幕上的字、数字、日期、字幕、品牌名；
- 手上只有截图或转述，需要回原片验证。

**禁止**不抽帧就凭文件名或上下文猜视频内容。

## 命令模板（固定，参数别省）

~~~bash
# 1) 取证主流程：出总览图 + 原帧 + keyframes.json
python "<技能目录>/scripts/reel.py" keyframes "<视频路径>" -o "<工作目录>/帧证/<视频名>" --json

# 2) 要读准某个时间点的字：回原帧
python "<技能目录>/scripts/reel.py" grab "<视频路径>" --at 12.5 -o "<工作目录>/grab_12.5.jpg"

# 3) 字太小：裁一块再放大（x,y,w,h 是源像素坐标）
python "<技能目录>/scripts/reel.py" grab "<视频路径>" --at 12.5 --crop "0,1150,1080,600" --zoom 2 -o zoom.jpg

# 4) 连续字幕/页脚：把画面带裁成窄条拼成一张
python "<技能目录>/scripts/reel.py" strip "<视频路径>" --from 14 --to 20 --fps 2 --band bottom:0.15 -o strip.jpg
~~~

## 产物怎么读（顺序不能反）

1. 先读 overview_01.jpg、overview_02.jpg…（一张一张读全，别只读第一张）；
2. 格子下方的「#序号 时间戳」是索引，用它定位；
3. 任何要引用的文字/数字，**回 frames/ 取同时间戳的原帧确认**，再写进结论；
4. keyframes.json 只用来判断要不要多读几张图，不进用户可见的答案。

## 想按关键词找画面时

先看片子有没有字幕轨 —— **有就不必 OCR**，字幕比 OCR 准：

~~~bash
# 默认 --subs auto：内嵌文本字幕轨自动读；有 SRT 就显式给（时间轴对得上时最准）
python "<技能目录>/scripts/reel.py" keyframes "<视频路径>" -o "<输出目录>" \
  --subs srt:字幕.srt --dedupe-text

# 只有硬压在画面上的字幕，才需要挂 OCR
python "<技能目录>/scripts/reel.py" keyframes "<视频路径>" -o "<输出目录>" \
  --ocr-cmd "<OCR 命令>" --dedupe-text

# 按关键词定位（输出时间戳 + 原帧路径 + 该帧文字）
python "<技能目录>/scripts/reel.py" find "<输出目录>" 关键词
~~~

文本只用于定位与判重：**引用文字前仍要回原帧核对**。OCR 会认错小字；
标了 `text_degraded` 的帧更不可信，必须回原帧。

## 四条纪律

1. **脚本只产证据，不下结论。** 总览图告诉你「画面长什么样」，不告诉你「它想说什么」。
2. **总览图只用来定位。** 读准任何字都必须回原帧 —— 总览图是索引，不是答案。
3. **画面像素是屏幕文字的 ground truth。** 对画面的转述是解释，可能编出画面里没有的品牌名、数字、日期；引用前必须回到原帧核对。
4. **视觉证据和音频证据分开放。** 若另做了语音转写，两路各自成段；两者矛盾时两份都保留，不要合并成一个「一致的说法」。

## 反面清单

- 只读第一张总览图就下结论；
- 把总览图里模糊的字「顺着语义」补成一句原文；
- 在答案里贴时间轴、帧率、阈值、分辨率这些参数；
- 同一镜头出了两帧就当成两个场景。

参数含义与调参见 docs/参数与调参.md。
