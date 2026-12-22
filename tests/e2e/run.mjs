// Chạy một kịch bản `async (page) => {...}` của thư mục này bằng gói npm `playwright`, không cần Playwright MCP.
//
//   node tests/e2e/run.mjs SCRIPT.js [--base URL | --old URL --new URL] [--side old|new] [--out DIR] [--shots DIR]
//                                    [--channel chrome] [--executable PATH] [--headed]
//
// Kịch bản giữ nguyên dạng cho MCP. Runner chỉ đổi chữ trong bản đọc vào bộ nhớ (file không bị sửa):
//   --base URL         thay cả hai địa chỉ 8801 (old) và 8802 (new) bằng URL (một server cho cả hai bên)
//   --old URL / --new URL   thay riêng từng địa chỉ
//   --side old|new     đổi hằng SIDE (func.js, ui.js, perf_batch.js)
//   --shots DIR        đổi thư mục ảnh chụp của ui.js, tính từ thư mục hiện tại (mặc định <out>/.playwright-mcp/ui, giống MCP)
// Thư mục dữ liệu của make_data.py lấy từ biến môi trường HMU_E2E_DATA_DIR.
// Kết quả: in JSON ra stdout; ghi <out>/<kịch bản>_result.json, và func_result_<side>.json (window.__rec của func.js).
// Trình duyệt: mặc định Chromium của Playwright; --channel chrome dùng Chrome cài sẵn; --executable PATH hoặc biến
// HMU_E2E_BROWSER dùng một file chạy cụ thể (trên NixOS: chromium từ nixpkgs). Mã thoát 0 khi kịch bản chạy xong, 1 khi lỗi.

import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import vm from 'node:vm';

const { values: opt, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    base: { type: 'string' },
    old: { type: 'string' },
    new: { type: 'string' },
    side: { type: 'string' },
    out: { type: 'string', default: '.' },
    shots: { type: 'string' },
    channel: { type: 'string' },
    executable: { type: 'string', default: process.env.HMU_E2E_BROWSER },
    headed: { type: 'boolean', default: false },
    help: { type: 'boolean', default: false },
  },
});

if (opt.help || positionals.length !== 1) {
  console.error('usage: node tests/e2e/run.mjs SCRIPT.js [--base URL | --old URL --new URL] [--side old|new] [--out DIR] [--shots DIR] [--channel NAME] [--executable PATH] [--headed]');
  process.exit(opt.help ? 0 : 2);
}
if (opt.side && !['old', 'new'].includes(opt.side)) {
  console.error('--side must be old or new');
  process.exit(2);
}

const scriptPath = resolve(positionals[0]);
if (process.env.HMU_E2E_DATA_DIR) process.env.HMU_E2E_DATA_DIR = resolve(process.env.HMU_E2E_DATA_DIR); // the server reads this path from its own folder
const baseName = basename(scriptPath, '.js');
const trimUrl = (u) => u.replace(/\/+$/, '');
let source;
try {
  source = readFileSync(scriptPath, 'utf8');
} catch (e) {
  console.error(`cannot read ${scriptPath}: ${e.message}`);
  process.exit(2);
}
const swap = (from, to) => { source = source.split(from).join(to); };
if (opt.base || opt.old) swap('http://127.0.0.1:8801', trimUrl(opt.old || opt.base));
if (opt.base || opt.new) swap('http://127.0.0.1:8802', trimUrl(opt.new || opt.base));
if (opt.side) source = source.replace(/const SIDE = '(?:old|new)';/, `const SIDE = '${opt.side}';`);
const side = opt.side || (source.match(/const SIDE = '(old|new)';/) || [])[1];
if (opt.shots) swap('.playwright-mcp/ui/', resolve(opt.shots).replace(/\\/g, '/') + '/'); // from the folder you ran in, not --out

let script;
try {
  script = vm.runInThisContext(`(${source}\n)`, { filename: scriptPath });
  if (typeof script !== 'function') throw new Error('the file is not one `async (page) => {...}` function');
} catch (e) {
  console.error(`cannot load ${scriptPath}: ${e.message}`);
  process.exit(2);
}

let chromium;
try {
  ({ chromium } = await import('playwright'));
} catch {
  console.error('the npm package "playwright" is not installed: npm i playwright (NixOS: use the nixpkgs playwright-driver and PLAYWRIGHT_BROWSERS_PATH, see tests/e2e/README.md)');
  process.exit(2);
}

mkdirSync(opt.out, { recursive: true });
process.chdir(opt.out); // relative paths in the scripts (ảnh chụp) land under --out

const launch = { headless: !opt.headed };
if (opt.channel) launch.channel = opt.channel;
if (opt.executable) launch.executablePath = opt.executable;
const browser = await chromium.launch(launch);
let code = 0;
try {
  const context = await browser.newContext({ acceptDownloads: true });
  const page = await context.newPage();
  const result = await script(page);
  const rec = await page.evaluate(() => window.__rec).catch(() => undefined); // func.js leaves its record on the page
  writeFileSync(`${baseName}_result.json`, JSON.stringify(result === undefined ? null : result, null, 1));
  if (rec !== undefined && rec !== null) writeFileSync(`func_result_${side || 'new'}.json`, JSON.stringify(rec, null, 1));
  console.log(JSON.stringify(result === undefined ? null : result, null, 1));
} catch (e) {
  console.error(`${baseName} failed: ${e.stack || e.message}`);
  code = 1;
} finally {
  await browser.close();
}
process.exit(code);
