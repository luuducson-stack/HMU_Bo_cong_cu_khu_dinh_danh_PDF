// Run with Node's standard library: node test_ui_file_issues.js
// A file that cannot be exported/reviewed shows up in a list under the toolbar: which file, which page, what exactly.
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm'), assert = require('node:assert/strict');
const elements = new Map();
function element() {
  const classes = new Set();
  return { children: [], classList: { add(x) { classes.add(x); }, remove(x) { classes.delete(x); },
    toggle(x, on) { if (on === undefined ? !classes.has(x) : on) classes.add(x); else classes.delete(x); },
    contains(x) { return classes.has(x); } }, getContext() { return {}; }, replaceChildren() { this.children = []; },
    append(...c) { this.children.push(...c); }, setAttribute(k, v) { this[k] = v; }, value: '', disabled: false, focus() {}, textContent: '' };
}
const ctx = vm.createContext({ console, structuredClone, Image: class {}, window: { addEventListener() {}, confirm: () => true },
  document: { getElementById(id) { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); },
    querySelectorAll() { return []; }, createElement: element, createTextNode: t => t },
  setTimeout() { return 1; }, clearTimeout() {}, requestAnimationFrame() {}, fetch: async () => { throw Error('unexpected request'); } });
let script = fs.readFileSync(path.join(__dirname, '..', 'ui', 'review.js'), 'utf8');
script = script.slice(0, script.lastIndexOf("fetch('/state')"));
vm.runInContext(script, ctx);

const run = code => vm.runInContext(code, ctx);
const rows = () => elements.get('fileIssues').children.filter(x => x.className === 'item');
const rowText = row => row.children.map(c => c.textContent).join(' | ');
const buttons = row => row.children.filter(c => c.onclick);

(async () => {
  run("data={job_id:'j1',source_file:'a.pdf',revision:1,pages:[{page:1,reviewed:true,manual_rects:[],proposals:[]},{page:2,reviewed:false,manual_rects:[],proposals:[]}]};"
    + "files=[{index:1,name:'a.pdf',job_id:'j1',pages:2,reviewed:1},{index:2,name:'b.pdf',job_id:'j2',pages:3,reviewed:0}];flush=async()=>{};show=()=>{};working=false");

  // 1) the list names the file, the page and the exact reason; a second report for the same file does not duplicate it
  run("addFileIssue({file:'a.pdf',page:2,message:'Trang 2: vùng che «vùng ký / ảnh chữ ký» chạm vào chữ lâm sàng cần giữ (N15).'})");
  assert.equal(elements.get('fileIssues').classList.contains('hide'), false);
  assert.equal(rows().length, 1);
  assert.match(rowText(rows()[0]), /a\.pdf.*Trang 2.*N15/);
  assert.deepEqual(buttons(rows()[0]).map(b => b.textContent), ['Đến trang 2'], 'active file: jump to the page');
  run("addFileIssue({file:'a.pdf',page:2,message:'cùng lỗi lặp lại'})");
  assert.equal(rows().length, 1, 'same file must keep a single row');

  // 2) another file gets its own row and an "open" button; success removes the row
  run("addFileIssue({file:'b.pdf',page:1,message:'Chưa duyệt hết các trang (còn trang 1, 3).',action:()=>{window.opened='b'}})");
  assert.equal(rows().length, 2);
  const open = buttons(rows()[1]).find(b => b.textContent === 'Mở / duyệt');
  assert.ok(open, 'other file: offer to open it');
  open.onclick();
  assert.equal(ctx.window.opened, 'b');
  run("clearFileIssue('a.pdf')");
  assert.equal(rows().length, 1);
  assert.match(rowText(rows()[0]), /b\.pdf/);

  // 3) a failed export reports the file/page from error_detail.where (never from the message text)
  run("fileIssues.clear();requestAsync=async()=>{const e=Error('Trang 2: vùng che chạm vào chữ lâm sàng cần giữ (N15).');"
    + "e.detail={category:'CODE_ERROR',message:'Trang 2: vùng che chạm vào chữ lâm sàng cần giữ (N15).',where:{file:'a.pdf',page:2,kind:'SIGNATURE_IMAGE',code:'N15'}};throw e}");
  await run("output(false)");
  assert.equal(rows().length, 1);
  assert.match(rowText(rows()[0]), /a\.pdf.*Trang 2.*N15/);

  // 4) a successful export of that file clears its row
  run("requestAsync=async()=>({file:'a_REDACTED.pdf',directory:'D:/out',count:1})");
  await run("output(false)");
  assert.equal(rows().length, 0);
  assert.equal(elements.get('fileIssues').classList.contains('hide'), true);

  // 5) exporting the folder lists every blocked file with its pages
  run("requestAsync=async()=>({count:0,directory:null,pending:[{index:2,source_name:'b.pdf',reason:'Chưa duyệt hết các trang (còn trang 1, 3).',where:{pages:[1,3],file:'b.pdf',index:2}},"
    + "{index:1,source_name:'a.pdf',reason:'Trang 2: vùng che chạm vào chữ lâm sàng cần giữ.',where:{page:2,file:'a.pdf',index:1}}]})");
  run("$('folderDestination').value='E:/ra';");
  await run("exportFolder()");
  assert.deepEqual(rows().map(r => rowText(r).match(/[ab]\.pdf/)[0]).sort(), ['a.pdf', 'b.pdf']);
  assert.match(rowText(rows().find(r => /b\.pdf/.test(rowText(r)))), /còn trang 1, 3/, 'all unreviewed pages are named');

  // 5b) a folder export that stops on one located error lists that file too
  run("fileIssues.clear();requestAsync=async()=>{const e=Error('Trang 3: lỗi.');e.detail={category:'FILE_ERROR',message:'Trang 3: lỗi.',source_file:'b.pdf',where:{file:'b.pdf',page:3}};throw e}");
  await run("exportFolder()");
  assert.equal(rows().length, 1);
  assert.match(rowText(rows()[0]), /b\.pdf — Trang 3: lỗi\./);

  // 6) the case picker marks files that have a problem
  assert.match(run("caseFileLabel(files[1])"), /^⚠ b\.pdf \(0\/3\)$/);
  assert.equal(run("caseFileLabel({name:'c.pdf',reviewed:1,pages:2})"), 'c.pdf (1/2)');

  // 7) a long root cause that only repeats the message is not appended to the toast
  const toast = run("formatErrorToast({category:'CODE_ERROR',message:'Trang 2: lỗi.',root_cause:'ValueError: Trang 2: lỗi.',error_type:'ValueError',code_location:{file:'engine.py',line:9}})");
  assert.equal(toast, 'Trang 2: lỗi.', 'a ValueError is a rule message: no code location');
  assert.equal(run("formatErrorToast({category:'CODE_ERROR',message:'x',error_type:'KeyError',code_location:{file:'engine.py',line:9}})"), '[Lỗi Code: engine.py:9] x (KeyError)');
  assert.equal(run("formatErrorToast({category:'FILE_ERROR',message:'Chưa duyệt hết'})"), 'Chưa duyệt hết', 'no placeholder file label');
  console.log('File issue list UI: PASS');
})().catch(e => { console.error(e); process.exitCode = 1; });
