async (page) => {
  // Functional run: the same user actions on one side, every visible outcome recorded for an old/new diff.
  const TARGETS = {old: 'http://127.0.0.1:8801', new: 'http://127.0.0.1:8802'}; // old: cây d9d4b39, new: cây đang làm
  const SIDE = 'old'; // 'old' hoặc 'new': chạy một lần cho mỗi bên rồi so kết quả
  // Thư mục make_data.py đã dựng. Trên Linux (run.mjs) đặt HMU_E2E_DATA_DIR; trong Playwright MCP sửa hằng này trước khi chạy.
  const DATA_DIR = (typeof process !== 'undefined' && process.env.HMU_E2E_DATA_DIR) || 'SET_DATA_DIR\\';
  if (DATA_DIR.startsWith('SET_')) throw new Error('Set DATA_DIR to the folder made by make_data.py (see tests/e2e/README.md)');
  // Ghép đường dẫn theo kiểu của DATA_DIR: 'C:\\x' dùng \, '/tmp/x' dùng /; dấu cuối của DATA_DIR không bắt buộc.
  const SEP = DATA_DIR.includes('/') ? '/' : '\\';
  const dataPath = (...parts) => [DATA_DIR.replace(/[\\/]+$/, ''), ...parts].join(SEP);
  const BASE = TARGETS[SIDE];
  const rec = {}, errors = [];
  const p = await page.context().newPage();
  p.on('pageerror', e => errors.push('pageerror: ' + e.message));
  p.on('console', m => { if (m.type() === 'error') errors.push('console: ' + m.text().slice(0, 200)); });
  await p.addInitScript(() => { window.__dlg = []; window.confirm = m => (window.__dlg.push('confirm: ' + m), true); window.alert = m => window.__dlg.push('alert: ' + m); window.prompt = m => (window.__dlg.push('prompt: ' + m), 'Tester'); });
  const txt = async sel => ((await p.textContent(sel).catch(() => null)) || '').replace(/\s+/g, ' ').trim();
  const status = () => txt('#status');
  const toasts = async () => p.$$eval('#toastContainer > *', ts => ts.map(t => t.textContent.replace(/\s+/g, ' ').trim()));
  const settle = async (ms = 1200) => { await p.waitForTimeout(ms); };
  const waitStatus = async (re, timeout = 120000) => p.waitForFunction(r => new RegExp(r).test(document.querySelector('#status').textContent), re.source, {timeout}).catch(() => {});
  const items = () => p.$$eval('#items > *', rs => rs.map(r => (r.querySelector('input[type=checkbox]')?.checked ? '[x] ' : '[ ] ') + r.textContent.replace(/\s+/g, ' ').trim()));

  // F1 home
  await p.goto(BASE + '/');
  await p.waitForFunction(() => /Data_Root/.test(document.querySelector('#workspaceDataRoot')?.textContent || ''));
  await settle();
  rec.F1_home = {title: await p.title(), version: await txt('#versionBadge'), heading: await txt('#workspaceHeading'),
    dataRoot: await txt('#workspaceDataRoot'), dataDeid: await txt('#workspaceDataDeidentified'),
    tabs: [await txt('#localMode'), await txt('#batchMode')], status: await status(),
    visibleButtons: await p.$$eval('button', bs => bs.filter(b => b.offsetParent).map(b => b.textContent.replace(/\s+/g, ' ').trim()))};

  // F2 error handling
  rec.F2_errors = {};
  await p.fill('#localPath', dataPath('khong_ton_tai.pdf')); await p.click('#loadPath'); await settle(2000);
  rec.F2_errors.missing_path = {status: await status(), toasts: await toasts()};
  await p.fill('#localPath', dataPath('not_a_pdf.bin')); await p.click('#loadPath'); await settle(2000);
  rec.F2_errors.not_pdf = {status: await status(), toasts: await toasts()};
  await p.fill('#workspaceName', 'ten/sai:*'); await p.click('#initWorkspace'); await settle(1500);
  rec.F2_errors.bad_workspace_name = {status: await status(), toasts: await toasts()};
  const codes = {};
  for (const [m, u] of [['GET', '/khong-ton-tai'], ['GET', '/audit'], ['GET', '/page/1'], ['POST', '/khong-ton-tai'], ['POST', '/save']]) {
    const r = m === 'GET' ? await p.request.get(BASE + u) : await p.request.post(BASE + u, {data: '{}'});
    codes[m + ' ' + u] = r.status() + ' ' + (await r.text()).slice(0, 120);
  }
  rec.F2_errors.http = codes;
  await p.goto(BASE + '/'); await p.waitForFunction(() => /Data_Root/.test(document.querySelector('#workspaceDataRoot')?.textContent || '')); await settle();

  // F3 one PDF, by hand: proposals, untick, draw a box, save, page done, audit, approve all, draft, export, download
  await p.fill('#localPath', dataPath('singles', SIDE + '_func.pdf'));
  await p.click('#loadPath');
  await p.waitForFunction(() => /\/\s*30/.test(document.querySelector('#pageTotal')?.textContent || ''), null, {timeout: 120000});
  await settle();
  rec.F3_single = {open_status: await status(), page1_items: await items(), proposalSummary: await txt('#proposalCountSummary'), mode: await txt('#shortcutContextBadge')};
  await p.locator('#items input[type=checkbox]').first().click(); await settle(600);
  rec.F3_single.after_untick = await items();
  await p.click('#mode'); await settle(300);
  const box = await p.locator('#canvas').boundingBox();
  await p.mouse.move(box.x + 300, box.y + 250); await p.mouse.down(); await p.mouse.move(box.x + 420, box.y + 300, {steps: 5}); await p.mouse.up();
  await settle(600);
  rec.F3_single.after_draw = await items();
  await p.click('#save'); await settle(1500);
  rec.F3_single.after_save = {status: await status(), toasts: await toasts()};
  await p.click('#done'); await settle(1500);
  rec.F3_single.after_done = {status: await status(), pageNo: await p.inputValue('#pageNo').catch(() => null)};
  await p.click('#viewAudit'); await settle(1500);
  rec.F3_single.audit = (await txt('#auditModal')).replace(/\d{4}-\d\d-\d\dT[\d:.+-]+|\d\d:\d\d(:\d\d)?/g, '<time>').slice(0, 1500);
  await p.keyboard.press('Escape'); await settle(500);
  await p.click('#approveAll'); await waitStatus(/30\/30/);
  rec.F3_single.after_approve_all = await status();
  await p.click('#draft'); await waitStatus(/thử|Đã xuất/); await settle(1500);
  rec.F3_single.after_draft = {status: await status(), toasts: await toasts()};
  await p.click('#export'); await waitStatus(/Đã xuất/); await settle(1500);
  rec.F3_single.after_export = {status: await status(), toasts: await toasts()};
  const href = await p.getAttribute('#download', 'href');
  if (href) { const r = await p.request.get(BASE + href); const b = await r.body(); rec.F3_single.download = {code: r.status(), type: r.headers()['content-type'], pdf: b.slice(0, 5).toString(), disposition: r.headers()['content-disposition']}; }

  // F4 queue: scan Data_Root, run, open each file, approve all, release; then workspace issues and workspace approval
  await p.click('#newCase'); await settle();
  await p.click('#scanWorkspaceRoot');
  await p.waitForSelector('#rootScanConfirm', {state: 'visible', timeout: 60000});
  rec.F4_queue = {scan_dialog: await txt('#rootScanDialog')};
  await p.click('#rootScanConfirm');
  await p.waitForFunction(() => /^5 file/.test(document.querySelector('#batchStatus').textContent), null, {timeout: 60000});
  await p.click('#batchStart');
  await p.waitForFunction(() => / 5 chờ duyệt/.test(document.querySelector('#batchStatus').textContent), null, {timeout: 600000, polling: 1000});
  await settle();
  rec.F4_queue.ready = {batchStatus: await txt('#batchStatus'), rows: await p.$$eval('#batchList > *', rs => rs.map(r => r.textContent.replace(/\s+/g, ' ').trim()))};
  rec.F4_queue.filter_options = await p.$$eval('#batchFilter option', os => os.map(o => o.value + '=' + o.textContent.trim()));
  rec.F4_queue.per_file = [];
  for (let i = 0; i < 5; i++) {
    await p.selectOption('#batchFilter', {index: 0}); await p.dispatchEvent('#batchFilter', 'change'); await settle(500);
    const row = p.locator('#batchList > *').filter({hasText: 'Chờ duyệt'}).first();
    const name = (await row.textContent()).replace(/\s+/g, ' ').trim().split(' · ')[0];
    await row.getByRole('button', {name: 'Mở / duyệt'}).click();
    await p.waitForFunction(() => /chưa duyệt|Đã duyệt/.test(document.querySelector('#status').textContent), null, {timeout: 60000});
    await settle(800);
    const opened = {name, status: await status(), page1_items: await items(), qc: await txt('#qcIssues')};
    await p.click('#approveAll'); await waitStatus(/toàn bộ/);
    await p.click('#export'); await waitStatus(/bàn giao|Lỗi|lỗi/); await settle(1200);
    opened.release = (await status()).replace(/[A-Z]:\\\S+|(?<![\w.])\/(?:tmp|home|var|root|nix|mnt|run|usr|opt|srv|Users)\/\S*/g, '<path>');
    rec.F4_queue.per_file.push(opened);
    await p.click('#batchMode').catch(() => {}); await settle(800);
  }
  await p.selectOption('#batchFilter', {index: 0}); await p.dispatchEvent('#batchFilter', 'change'); await settle(500);
  rec.F4_queue.after_release = {batchStatus: await txt('#batchStatus'), rows: await p.$$eval('#batchList > *', rs => rs.map(r => r.textContent.replace(/\s+/g, ' ').trim()))};
  await p.click('#wsRefresh').catch(() => {}); await settle(2500);
  rec.F4_queue.ws_issues = {summary: await txt('#wsIssuesSummary'), list: await txt('#wsIssuesList'), patterns: await txt('#wsPatterns'), approveHint: await txt('#wsApproveHint'), approveEnabled: await p.isEnabled('#wsApprove')};
  if (await p.isEnabled('#wsApprove')) {
    await p.click('#wsApprove'); await settle(1000);
    rec.F4_queue.ws_dialog = await txt('#wsApproveDialog');
    await p.check('#wsConsent').catch(() => {}); await p.fill('#wsReviewer', 'Tester').catch(() => {});
    await p.click('#wsApproveConfirm').catch(() => {}); await settle(4000);
    rec.F4_queue.ws_approved = {status: await status(), toasts: await toasts(), summary: await txt('#wsIssuesSummary')};
  }

  // F5 keyboard: the left-hand pad toggles with the backquote key
  const padVisible = () => p.isVisible('#shortcutGrid');
  const before = await padVisible(); await p.keyboard.press('Backquote'); await settle(400); const after = await padVisible();
  await p.keyboard.press('Backquote'); await settle(300);
  rec.F5_shortcuts = {before, after, restored: await padVisible()};

  // F6 update dialog (no network: only opens and reads the local version)
  await p.click('#openUpdateModal'); await settle(1500);
  rec.F6_update = {info: await txt('#updateCurrentInfo'), heading: await txt('#updateHeading')};
  await p.click('#closeUpdateModal').catch(() => {});

  rec.dialogs = await p.evaluate(() => window.__dlg);
  rec.errors = errors;
  await p.close();
  await page.evaluate(r => { window.__rec = r; }, rec);
  return Object.keys(rec);
}
