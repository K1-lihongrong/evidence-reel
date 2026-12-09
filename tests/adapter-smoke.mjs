/**
 * 适配器冒烟测试：不启动宿主，用假 ctx 验证插件注册与 CLI 调用链路。
 * 用法：node tests/adapter-smoke.mjs "<视频路径>"
 */
import fs from 'node:fs';
import path from 'node:path';
import { apply, name, inject } from '../plugin/index.js';

// BOM 守卫：scripts/ocr_windows.ps1 必须带 UTF-8 BOM。
// 任何编辑器/脚本重写这个文件都可能吃掉 BOM，而 powershell.exe 5.1 没有 BOM 会按 ANSI 读，
// 中文注释直接把语法打崩 —— 这一步静默坏过一次，所以在这里钉住。
{
  const ps1 = new URL('../scripts/ocr_windows.ps1', import.meta.url);
  const head = fs.readFileSync(ps1).subarray(0, 3);
  const ok = head[0] === 0xef && head[1] === 0xbb && head[2] === 0xbf;
  console.log('ocr_windows.ps1 BOM: ' + (ok ? 'ok' : 'MISSING'));
  if (!ok) {
    throw new Error('scripts/ocr_windows.ps1 缺少 UTF-8 BOM：powershell.exe 5.1 会按 ANSI 读，中文会语法错');
  }
}

const regs = [];
const ctx = { tools: { register: (def) => regs.push(def) } };
apply(ctx);

console.log('plugin=' + name + '  inject=' + inject.join(','));
console.log('tools=' + regs.map((r) => r.name).join(','));

for (const def of regs) {
  const p = def.parameters || {};
  const props = Object.keys(p.properties || {});
  console.log('  ' + def.name + ' 参数=' + props.join('|') + '  必填=' + (p.required || []).join('|'));
  if (!def.description || def.description.length < 20) throw new Error(def.name + ' 缺 description');
  if (typeof def.execute !== 'function') throw new Error(def.name + ' 缺 execute');
}

const video = process.argv[2];
if (!video) {
  console.log('没给视频，跳过 execute 部分');
  process.exit(0);
}

const kf = regs.find((r) => r.name === 'evidence_reel');
const outDir = path.resolve('reports/out/smoke');
console.log('--- evidence_reel 执行');
const res = await kf.execute({ video, out_dir: outDir, max_gap: 8, max_frames: 12 });
console.log('ok=' + res.ok + ' 关键帧=' + res.keyframe_count + ' 总览图=' + res.sheets.length +
            ' 每格=' + (res.layout && res.layout.cell_w));

const fr = regs.find((r) => r.name === 'evidence_reel_frame');
console.log('--- evidence_reel_frame 执行（取帧）');
const grab = await fr.execute({ video, at: 20, out: path.join(outDir, 'smoke_grab.jpg') });
console.log('ok=' + grab.ok + ' file=' + grab.file);

console.log('--- 条带执行');
const strip = await fr.execute({
  video, from: 14, to: 15, band: 'bottom:0.15', fps: 2,
  out: path.join(outDir, 'smoke_strip.jpg'),
});
console.log('ok=' + strip.ok + ' file=' + strip.file);

console.log('--- 错误路径（不该静默成功）');
try {
  await fr.execute({ video, out: path.join(outDir, 'x.jpg') });
  console.log('BAD: 缺 at/from 竟然成功了');
  process.exitCode = 1;
} catch (e) {
  console.log('预期报错: ' + String(e.message).slice(0, 80));
}
