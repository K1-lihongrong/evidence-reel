# 帧证 · evidence-reel

> **把视频压成证据包，只陈述画面，不下结论。**

一段 60 秒的竖屏短片，压成 3~4 张关键帧总览图（每张 8 格、每格 387px、长边不破 1600），
外加一串带时间戳的原帧和一份 JSON。模型读图就能看完整个片子的画面推进，
要核屏幕上的字，再回原帧取全分辨率画面。

- **不产语义结论。** 脚本只负责把画面摆出来，讲的是什么由读图的那一方判断。
- **总览图只用来定位。** 任何要读准的字、数字、日期，必须回原帧 —— 总览图是索引，不是答案。
- **图面不印元数据。** 尺寸/时长/阈值一律进 `keyframes.json`，图上的高度全留给画面。
- **屏幕文字可检索（可选）。** 给一条 OCR 命令，每帧的屏幕文字就写进 JSON：
  既能把「同一张卡、讲者只是动了」的重复帧去掉，也能按关键词直接定位时间点。

---

## 安装：交给 agent 就行

把下面这段**整个**复制给它 —— 链接是完整的，不需要你再补上下文：

> 仓库：https://github.com/K1-lihongrong/evidence-reel
> 安装步骤：https://github.com/K1-lihongrong/evidence-reel/blob/main/docs/新机器安装.md
>
> 按该文档把 evidence-reel 装好，然后 cd 进仓库跑 `python scripts/reel.py ocr-check`，
> 告诉我：哪个 OCR 后端可用、多少秒一帧、它建议的完整 `--ocr-cmd` 命令。
> **装 OCR 之前先问我** —— 那会往我的环境里加 200MB 以上，不要自己决定。

那份文档里有：前提检查、**给 agent 的 8 步执行清单**、OCR 三选一（含体积与准确度代价）、skill 装法、
验收线（长边 ≤1600 / 格宽 ≥320 / 帧数 ≈ 时长÷2.5）、以及**六个我亲自踩过的故障**。
环境配置是 agent 的活，README 不再复述。

## 已经装好了？常用的五条

```powershell
# 1) 抽关键帧 + 总览图（最常用）
python scripts\reel.py keyframes "视频.mp4" -o "帧证\视频名"

# 2) 任意时间点取原帧（核对屏幕文字）
python scripts\reel.py grab "视频.mp4" --at 20.0 -o frame.jpg

# 3) 取原帧并放大一块区域（x,y,w,h 是源像素坐标）
python scripts\reel.py grab "视频.mp4" --at 20.0 --crop "0,300,1080,500" --zoom 2 -o zoom.jpg

# 4) 把某段时间的画面带裁成窄条拼接（连续字幕/页脚核对）
python scripts\reel.py strip "视频.mp4" --from 14 --to 16 --fps 4 --band bottom:0.18 -o strip.jpg

# 5) 只看元数据
python scripts\reel.py probe "视频.mp4"
```

要屏幕文字（去重 + 关键词检索）就挂一条 OCR 命令。**先自检再选后端**：

```powershell
python scripts\reel.py ocr-check
```

它现场生成测试图、把可用后端逐个跑一遍、报真实耗时；**缺的只报价不自动装**。
后端怎么选、实测数据、`--dedupe-text` 的去重规则，都在 [docs/参数与调参.md](docs/参数与调参.md)。

加上文字之后这样用：

```powershell
# OCR 命令两种写法都行。路径含空格时 JSON 数组最稳：
$ocr = '["E:/.LLM-AGENTS/Tools/Python_virtual_library/rapidocr/Scripts/python.exe",
         "<本仓库>/scripts/ocr_rapidocr.py"]'
python scripts\reel.py keyframes "视频.mp4" -o "帧证/视频名" --ocr-cmd $ocr --dedupe-text

# 也可以整段加引号（按 Windows 命令行规则切分，会正确剥掉引号）
$ocr = '"C:/Program Files/Python/python.exe" "<本仓库>/scripts/ocr_rapidocr.py"'

# 有了文字就能按关键词定位
python scripts\reel.py find "帧证/视频名" 透支
```

产物：

```
帧证/视频名/
├── overview_01.jpg …          ← 先读这些（每张 8 格，格下 #序号 时间戳）
├── frames/kf_003_12.500s.jpg  ← 原帧，要读准字时按时间戳取
└── keyframes.json             ← 全部元数据
```

### 有字幕轨就别猜像素

内嵌文本字幕轨、外挂 SRT 是**精确到毫秒的现成文本**，比 OCR 又准又快。装配好之后 `--subs auto`（默认）会自动用它：

```powershell
# 什么都不用加：有内嵌字幕轨就自动读，没有才走 OCR
python scripts\reel.py keyframes "课程.mp4" -o "帧证/课程" --dedupe-text

# 外挂字幕（时间轴对得上时最准）
python scripts\reel.py keyframes "课程.mp4" -o "帧证/课程" --subs srt:课程.srt --dedupe-text
```

优先级是：`--subs srt:路径` > 内嵌文本轨 > OCR。已经有字幕文本的帧**不再送 OCR**。

两条边界写死在这儿：

- **位图字幕轨（PGS / VobSub）不冒充文本。** 它是图片帧，解出来也得 OCR；`detect.subs` 里标 `kind: bitmap` 并回落 OCR。
- **显式指定的 SRT 打不开就报错退出（exit 2）**，不静默回落 —— 你点名要的东西不能装作没给。

字幕只覆盖不到 20% 的关键帧时（常见于外挂字幕时间轴偏移），会自动回落 OCR，并在 `detect.subs.fell_back` 里记一笔。


---

## 三条 60s 竖屏片实测

`tests/ground-truth.json` 存着三条片子的分镜切点（摘自《三条混剪脚本.md》），
`scripts/regress.py` 用它算召回 —— 每个镜头段内至少要有 1 帧。

| 视频 | 时长 | 画面 | 关键帧 | 总览图 | 每格宽 | 长边 | 镜头召回 | 耗时 |
|---|---|---|---|---|---|---|---|---|
| 01_抖音_熬夜负债 | 60s | 1080×1920 | 23 | 3 | 387 | 1598 | 100% | 12.8s |
| 02_小红书_身体系统 | 60s | 1080×1920 | 25 | 4 | 387 | 1598 | 100% | 13.3s |
| 03_快手_83岁病例 | 60s | 1080×1920 | 26 | 4 | 387 | 1598 | 100% | 13.9s |

开 **`--ocr-cmd` + `--dedupe-text`** 后（同一批片子，多花 OCR 时间换更少的帧）：

| 视频 | 关键帧 | 总览图 | 镜头召回 | 耗时 |
|---|---|---|---|---|
| 01_抖音_熬夜负债 | 17（-6） | 3 | 100% | 43.0s |
| 02_小红书_身体系统 | 24（-1） | 3 | 100% | 50.8s |
| 03_快手_83岁病例 | 22（-4） | 3 | 100% | 45.8s |

复跑：

```powershell
python scripts\regress.py --dir "<视频目录>" --md reports\regression.md
```

### 换一种片子：横屏 · AV1 · 2.6 分钟 · 快剪 MV

拿一条 B 站 AI 宣传 MV（852×480、AV1、156.7 秒、英文屏幕字）试泛化，不调任何参数：

| 项 | 结果 |
|---|---|
| 关键帧 | 67（52 个变化事件 + 15 帧补帧，未触发裁剪） |
| 排版 | 自动切成 **4 列 × 7 行 = 28 格/张**，格 349×197，长边 1599 |
| 可读性 | 28 格全部可读：`ChatGPT, please don't` / `SINGULARITY'S` / `1E30 FLOP/s` / `SAFE ENOUGH` / `I'M` |
| OCR | 67 帧 90 秒；`find SAFE` 命中 6 处；文本去重删 0 帧（那些帧确实是不同信息，没误删） |

### 再换一种：10 分 27 秒的口播访谈

`BV1DckQzQEb4`（852×480、627 秒、全程黄底字幕条）。结果 **96 帧 / 4 张**，但 `escalated: true`：
片子有 **292 个变化事件**，96 是自动上限（`时长/2.2`，夹 28~96）。

这条片子暴露了长视频的真正限制：**关键帧数 ≈ 字幕条数**。字幕每 2~4 秒换一条，10 分钟就是 150+ 条，
96 帧只能覆盖一半。这不是算法坏，是「一屏看完 10 分钟」本身有上限。

所以长视频的正确用法是两段式：

```powershell
python scripts\reel.py keyframes "长.mp4" -o "帧证/长"              # 粗档：看结构
python scripts\reel.py keyframes "长.mp4" -o "帧证/长_4分" --range 240:300   # 局部加密
```

`--range` 只处理那一段，时间戳仍是全片绝对时间（实测 240:300 出 241.25s…297.0s）。

> 竖屏模板套横屏会算错格子 —— 这三条片子验证了自动排版真的在按画幅算，而不是把竖屏参数换个方向。
> 同时暴露了一个真实缺陷并已修复：`--max-frames` 原来是固定 32（照 60 秒片子调的），
> 这条 156 秒的片子 52 个事件全被裁掉。现在默认**按时长自动**（约 2.2 秒一帧，夹在 28~96）。

---

## 为什么不是简单抽帧

三件事决定了它跟「每 N 秒存一张图」不一样：

**1. 竖屏必须自动排版。** 读图工具把整张图压到长边约 1568px，**每格最终吃到的像素只由
「一格占整张图多大比例」决定**，跟图做多大无关。横屏的 3 列 4 行套到 1080×1920 竖屏上，
长边会变成高度，整张被压到 40%，每格只剩 213px，屏幕大字全糊。
所以排版是反着算的：先定长边上限，再反推一格能有多宽，格数不够就多分几张。
竖屏 9:16 的结果是 **4 列 2 行 = 8 格/张，每格 387px**。

**2. 局部变化按「面积」算，不按「极值」算。**
8×8 分块差如果取「所有块里的最大值」，700 个块里总有一块在动（颗粒、噪声、动效），
实测 87% 的相邻帧都会被判成「变了」。改成「强变化块占比」（面积口径）后回落到 20%~35%，
与镜头数吻合。这是本项目最重要的一处修正。

**3. 两路阈值各自自适应。**
全画面差和面积占比量纲不同，共用一个夹逼区间会被同时夹死 —— 实测 `sensitivity`
从 2.5 调到 6.0，选帧结果一个字都不变。分开之后它才是真的旋钮。

选帧再分三步：事件选帧（等动画停稳，最多往事件里走 1.2s）→ 间隔补帧（相邻超过 4s 就在
中段补一帧，只按变化强度补会补到转场里）→ 均匀裁剪（破上限时保首末、均匀抽，不按得分砍）。

---

## 已知限制

- **同一镜头内会出多帧。** 判据是「画面变了」，不是「信息变了」；讲者动一下在 4fps 下
  也算一次变化。要更省 token 就调大 `--max-gap` 或调高 `--sensitivity`，代价是可能漏镜头。
- **抽样率不是越高越好。** 实测 10fps 反而帧数更多：相邻帧差被摊薄 → 中位数下降 →
  阈值降低 → 事件变多。默认 4fps。
- **整屏很慢的渐变**（慢推镜、淡入淡出）可能被当成长事件，只取到事件末尾一帧。
- **OCR 是可选外挂，不是内置。** 主流程不依赖任何 OCR 引擎；`--ocr-cmd` 指向一个
  「吃图片路径、吐 JSON」的命令即可（自带 `scripts/ocr_rapidocr.py` 适配 RapidOCR）。
  不给它就跟纯像素模式一样，只是没有文字与检索能力。
- **不做语音转写。** 要读字幕/旁白就 `grab`/`strip` 出画面自己看，或另接 ASR。
  注意这不等于读不到字幕：**内嵌字幕轨与 SRT 会读**（文本轨），只有硬压在画面上的字幕才靠 OCR。
- **位图字幕轨（PGS / VobSub）不当文本。** 它是图片帧，只能回落 OCR；`detect.subs.kind` 会写 `bitmap`。
- **外挂 SRT 的时间轴偏了就会错位。** 覆盖率低于 20% 时自动回落 OCR，但更干脆的做法是 `--subs off`。
- **超上限被裁时会说清楚。** `detect.limits` 给 {reason, wanted, kept, fix}；627 秒口播片实测 292 个变化点被裁到 96 帧。
- **像素级去重默认关。** 四种相似度（像素/SSIM/边缘/直方图）与变化面积在同镜头/跨镜头两类上
  分布全部重叠，阈值 0.10 只省 1 帧还伤召回。按信息去重靠的是文本指纹，不是像素 ——
  实测数据见 [docs/参数与调参.md](docs/参数与调参.md)。

---

## 目录

```
scripts/reel.py          CLI 入口
scripts/reel_decode.py   ffprobe 探测 / 低分辨率抽样 / 原帧取证 / 条带
scripts/reel_diff.py     双路差分 + 自适应阈值 + 事件选帧 + 间隔补帧
scripts/reel_layout.py   按画幅求解每张几格 + 总览图合成
scripts/reel_subs.py     字幕优先：内嵌文本轨与外挂 SRT
scripts/regress.py       批量回归：召回率 / 帧数 / 排版 / 耗时
tests/ground-truth.json  三条片子的分镜切点
docs/新机器安装.md        一页式安装 + 给 agent 的执行清单
docs/证据使用纪律.md      四条纪律
docs/参数与调参.md        参数速查、OCR 后端选型、按信息去重的实测
plugin/                  DSH 插件（experimental，已冻结，只调 CLI）
```

---

## DSH 插件（experimental，已冻结）

`plugin/` 只是把 CLI 包成工具（`evidence_reel` / `evidence_reel_frame`），让它们在 DSH 工具表里出现、
参数由宿主校验；**没有算法，也不会再加功能**。同样的能力用技能装也能用，且改完即生效、不用重启 ——
所以推荐路径始终是安装技能，插件只在「想要工具化调用」时才值得配。
规范与验证：`plugin/package.json`、`plugin/cordis.patch.yml`（自带的 patch 层）、
`tests/adapter-smoke.mjs`（假 ctx 跑一遍注册与调用，不启动宿主）。

> 为什么冻结：它省下的只是「少拼一次命令行」，不省对话轮次；而代价是 npm 包 + profile 注册 + 重启才生效。

---

## 关于 GPL

设计思路（自适应阈值区间、分块差分、等稳定帧、图面不印元数据）参考了
[ztough926/video-understanding](https://github.com/ztough926/video-understanding) 的公开描述，
**代码全部从零实现，未复制或改写其任何源文件**（该项目为 GPL-3.0，代码级复用会传染许可）。
原帧取证与「画面像素优先」的做法借鉴自 MIT 许可的
[Mo1ssanite/video-digest](https://github.com/Mo1ssanite/video-digest) 与
[TongPeng-1/dsh-video-understanding](https://github.com/TongPeng-1/dsh-video-understanding)。

## 许可

MIT
