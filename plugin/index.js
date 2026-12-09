/**
 * 帧证 evidence-reel · DSH 插件（薄适配器）
 *
 * 只做三件事：把工具参数拼成 CLI 命令 → spawn → 把 stdout 的 JSON 变回结构化结果。
 * **不含任何图像逻辑**：差分、排版、取帧全在 scripts/reel.py。
 *
 * 为什么用 spawn 数组而不是 shell 字符串：仓库路径与视频路径都可能含空格、中文、
 * 全角括号，走 shell 必然踩引号；参数数组天然安全。
 */
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REEL = path.resolve(HERE, '..', 'scripts', 'reel.py');

/** Cordis 插件名。 */
export const name = 'evidence-reel';

/** 只依赖宿主的工具注册表。 */
export const inject = ['tools'];

function text(value) {
  const body = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  return [{ type: 'text', text: body }];
}

const OUTPUT = {
  schema: { type: 'object', description: '帧证结构化结果' },
  render: (_args, value) => text(value),
};

function schema(properties, required = []) {
  return { type: 'object', properties, ...(required.length ? { required } : {}) };
}

/** 跑一次 CLI，返回 stdout（约定为单行 JSON）。 */
function runCli(args) {
  const python = process.env.VV_PYTHON || 'python';
  return new Promise((resolve, reject) => {
    const child = spawn(python, [REEL, ...args], { windowsHide: true });
    let out = '';
    let err = '';
    child.stdout.on('data', (chunk) => { out += chunk.toString('utf8'); });
    child.stderr.on('data', (chunk) => { err += chunk.toString('utf8'); });
    child.on('error', (e) => {
      reject(new Error(
        '无法启动 Python（' + python + '）：' + e.message +
        '。请把它放进 PATH，或设置环境变量 VV_PYTHON 指向 python.exe。'));
    });
    child.on('close', (code) => {
      if (code !== 0) {
        const detail = (err || out || '').trim().split('\n').slice(-12).join('\n');
        reject(new Error('reel.py 退出码 ' + code + '：\n' + (detail || '(无输出)')));
        return;
      }
      resolve(out);
    });
  });
}

/** 取最后一行非空输出当 JSON（--json 约定只吐一行）。 */
function lastJson(stdout) {
  const lines = stdout.trim().split('\n').filter((s) => s.trim().startsWith('{'));
  if (!lines.length) throw new Error('CLI 没有返回 JSON：\n' + stdout.slice(-500));
  return JSON.parse(lines[lines.length - 1]);
}

function stemOf(p) {
  return path.basename(p).replace(/\.[^.]+$/, '');
}

export function apply(ctx) {
  /**
   * 取证主流程：关键帧总览图 + 原帧 + keyframes.json
   */
  const keyframes = {
    name: 'evidence_reel',
    description:
      '把视频压成证据包：关键帧总览图（每张 8 格，格下带序号与时间戳）+ 按时间戳命名的原帧 + keyframes.json。' +
      '返回各总览图的绝对路径，读图后再判断内容。总览图只用来定位：要引用屏幕上的文字/数字，' +
      '必须再用 evidence_reel_frame 取原帧核对。不做 OCR、不做语音转写、不下语义结论。',
    parameters: schema({
      video: { type: 'string', description: '视频文件绝对路径（mp4/mov/mkv/gif 等）' },
      out_dir: {
        type: 'string',
        description: '输出目录。省略则写到当前目录下的 帧证/<视频名>/',
      },
      max_gap: {
        type: 'number',
        description: '相邻关键帧最大间隔秒数，默认 4。调大更省 token，但可能漏镜头。',
      },
      sensitivity: {
        type: 'number',
        description: '变化检测灵敏度倍数，默认 2.5。帧太多就调大，漏镜头就调小。',
      },
      max_frames: {
        type: 'number',
        description: '关键帧上限，默认 32。破了会按时间均匀裁。',
      },
      min_cell_width: {
        type: 'number',
        description: '每格最小宽度，默认 320。图糊就调大（每张格数变少、张数变多）。',
      },
    }, ['video']),
    output: OUTPUT,
    async execute(args) {
      const video = path.resolve(String(args.video));
      const outDir = args.out_dir
        ? path.resolve(String(args.out_dir))
        : path.join(process.cwd(), '帧证', stemOf(video));

      const cli = ['keyframes', video, '-o', outDir, '--json'];
      if (args.max_gap !== undefined) cli.push('--max-gap', String(args.max_gap));
      if (args.sensitivity !== undefined) cli.push('--sensitivity', String(args.sensitivity));
      if (args.max_frames !== undefined) cli.push('--max-frames', String(args.max_frames));
      if (args.min_cell_width !== undefined) cli.push('--min-cell-width', String(args.min_cell_width));

      const summary = lastJson(await runCli(cli));
      return {
        ok: true,
        out_dir: summary.out_dir,
        keyframe_count: summary.keyframe_count,
        sheets: (summary.sheets || []).map((s) => path.join(summary.out_dir, s)),
        frames_dir: path.join(summary.out_dir, 'frames'),
        json: path.join(summary.out_dir, 'keyframes.json'),
        layout: summary.layout,
        detect: summary.detect,
        next: '先读 sheets 里的每一张；要引用屏幕文字就用 evidence_reel_frame 取原帧核对。',
      };
    },
  };

  /**
   * 取证单点：任意时间点原帧，可裁剪放大；也可把一段时间的画面带拼成条带图。
   */
  const frame = {
    name: 'evidence_reel_frame',
    description:
      '从视频取一张原分辨率画面（可裁剪一块并放大），或把某段时间的某条画面带裁成窄条拼成一张图。' +
      '用途：核对总览图里看不清的屏幕文字、数字、日期、字幕。x,y,w,h 用源视频像素坐标。',
    parameters: schema({
      video: { type: 'string', description: '视频文件绝对路径' },
      out: { type: 'string', description: '输出图片绝对路径（.jpg）' },
      at: { type: 'number', description: '取帧时间点（秒）。与 from/to 二选一。' },
      crop: {
        type: 'string',
        description: '裁剪区域 x,y,w,h（源像素）。省略则取整帧。',
      },
      zoom: { type: 'number', description: '裁剪后整数倍放大，默认 1。' },
      from: { type: 'number', description: '条带起点（秒）。给了 from 就按条带模式走。' },
      to: { type: 'number', description: '条带终点（秒）。' },
      band: {
        type: 'string',
        description: '条带取哪一带：bottom:0.15 / top:0.1 / middle:0.2 / full / x,y,w,h。默认 bottom:0.15。',
      },
      fps: { type: 'number', description: '条带抽帧率，默认 2。' },
    }, ['video', 'out']),
    output: OUTPUT,
    async execute(args) {
      const video = path.resolve(String(args.video));
      const out = path.resolve(String(args.out));
      const isStrip = args.from !== undefined && args.to !== undefined;

      if (isStrip) {
        const cli = ['strip', video, '--from', String(args.from), '--to', String(args.to), '-o', out];
        if (args.band) cli.push('--band', String(args.band));
        if (args.fps !== undefined) cli.push('--fps', String(args.fps));
        await runCli(cli);
        return { ok: true, mode: 'strip', file: out };
      }

      if (args.at === undefined) {
        throw new Error('要么给 at（取单帧），要么给 from 与 to（取条带）。');
      }
      const cli = ['grab', video, '--at', String(args.at), '-o', out];
      if (args.crop) cli.push('--crop', String(args.crop));
      if (args.zoom !== undefined) cli.push('--zoom', String(args.zoom));
      await runCli(cli);
      return { ok: true, mode: 'frame', file: out, at: args.at };
    },
  };

  ctx.tools.register(keyframes);
  ctx.tools.register(frame);
  console.log('[evidence-reel] 已注册 ' + keyframes.name + ', ' + frame.name + '（CLI=' + REEL + '）');
}
