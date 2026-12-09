# 更新记录

## v1.1.0 — 2026-12-09

对着 sense-now 与 dsh-omni 的实测对比做过一轮取舍，只补两个诚实可修的短板；
索引、音频、生成那一路明确不做（理由见提交信息）。

### 新增

- **字幕优先**：内嵌文本字幕轨与 `--subs srt:路径`。优先级 `srt` > 内嵌文本轨 > OCR；
  已有字幕文本的帧不再送 OCR。位图轨（PGS/VobSub）标 `kind: bitmap` 回落 OCR，绝不冒充文本。
  覆盖率 < 20% 自动回落并记 `detect.subs.fell_back`；显式 `srt:` 打不开退出码 2。
- **`detect.limits[]`**：结构化裁剪原因 `{reason, wanted, kept, limit, fix}`，另记 `min_gap` 补不进帧的空洞数。
- **`keyframes[].text_confidence` / `text_degraded`**：OCR 置信度与降级档。两边都不可靠时面积闸从 0.5 收到 0.25，
  避免两帧不同画面被认成同一串乱码而误并。`find` 会标注不可靠文本。
- 单测：`tests/test_limits.py`、`tests/test_dedupe.py`、`tests/test_subs.py`（共 28 项）。

### 变更

- `--dedupe-text` 不再要求 `--ocr-cmd`（有字幕文本就能去重）。
- `detect.escalated` 降级为过渡字段，v1.2 移除；请改读 `detect.limits`。
- 非 JSON 输出在触限时多打一行「想要几帧、保留几帧、下一步动什么」。

### 兼容

- `schema` 仍是 `evidence-reel/1`：只加字段，未改旧字段语义。
- 默认跑法不变。唯一的默认行为变化对**带文本字幕轨**的片子生效（自动改走字幕），
  三条真片（硬字幕）实测关键帧数与召回完全不变（23/25/26，100%）。

### 未覆盖

- 位图字幕轨只做识别与回落，不做其 OCR 专用流程。
- 内嵌字幕的时间轴偏移、多语言轨择一（当前取 default 或第一条文本轨）。

## v1.0.0 — 2026-12-09

首个版本：CLI 六个子命令、按画幅自动排版、OCR 契约与两个适配器、文本级去重、
长视频 `--range` 两段式、最小 CI 与 v1.0.0 发布。
