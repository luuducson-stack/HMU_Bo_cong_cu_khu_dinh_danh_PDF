async (page) => {
  // Visual run: reach the same screens on one side and screenshot each; elements that show machine paths are masked.
  const TARGETS = {old: 'http://127.0.0.1:8801', new: 'http://127.0.0.1:8802'}; // old: cây d9d4b39, new: cây đang làm
  const SIDE = 'old'; // 'old' hoặc 'new': chạy một lần cho mỗi bên rồi so kết quả
  // Thư mục make_data.py đã dựng. Trên Linux (run.mjs) đặt HMU_E2E_DATA_DIR; trong Playwright MCP sửa hằng này trước khi chạy.
  const DATA_DIR = (typeof process !== 'undefined' && process.env.HMU_E2E_DATA_DIR) || 'SET_DATA_DIR\\';
  if (DATA_DIR.startsWith('SET_')) throw new Error('Set DATA_DIR to the folder made by make_data.py (see tests/e2e/README.md)');
  // Ghép đường dẫn theo kiểu của DATA_DIR: 'C:\\x' dùng \, '/tmp/x' dùng /; dấu cuối của DATA_DIR không bắt buộc.
  const SEP = DATA_DIR.includes('/') ? '/' : '\\';
  const dataPath = (...parts) => [DATA_DIR.replace(/[\\/]+$/, ''), ...parts].join(SEP);
  const BASE = TARGETS[SIDE];
  const OUT = '.playwright-mcp/ui/' + SIDE + '/';
  const shots = [];
  const p = await page.context().newPage();
  await p.addInitScript(() => { window.confirm = () => true; window.alert = () => {}; window.prompt = () => 'Tester'; });
  const mask = () => ['#workspaceDataRoot', '#workspaceDataDeidentified', '#workspaceName', '#batchPaths', '#folderDestination', '#localPath', '#toastContainer', '#status', '#batchResult', '#folderResult']
    .map(s => p.locator(s));
  const shot = async (name, opts = {}) => {
    await p.waitForTimeout(700);
    await p.screenshot({path: OUT + name + '.png', fullPage: true, animations: 'disabled', caret: 'hide', mask: mask(), maskColor: '#FF00FF', ...opts});
    shots.push(name);
  };
  const ready = () => p.waitForFunction(() => /Data_Root/.test(document.querySelector('#workspaceDataRoot')?.textContent || ''));

  for (const [w, h, tag] of [[1440, 900, 'desktop'], [768, 1024, 'tablet'], [390, 844, 'phone']]) {
    await p.setViewportSize({width: w, height: h});
    await p.goto(BASE + '/'); await ready();
    await shot('01_home_' + tag);
  }
  await p.setViewportSize({width: 1440, height: 900});
  await p.goto(BASE + '/'); await ready();
  await p.keyboard.press('Backquote'); await shot('02_home_pad_hidden'); await p.keyboard.press('Backquote');
  await p.click('#batchMode'); await shot('03_queue_empty');
  await p.click('#openUpdateModal'); await shot('04_update_modal'); await p.click('#closeUpdateModal');

  // one PDF open for review
  await p.click('#localMode');
  await p.fill('#localPath', dataPath('singles', SIDE + '_1.pdf')); await p.click('#loadPath');
  await p.waitForFunction(() => /\/\s*30/.test(document.querySelector('#pageTotal')?.textContent || ''), null, {timeout: 120000});
  await p.waitForResponse(r => r.url().includes('/page/1?')).catch(() => {});
  await shot('05_review_page1');
  await p.click('#mode'); await shot('06_review_draw_mode'); await p.click('#mode');
  await p.click('#viewAudit'); await shot('07_audit_modal'); await p.keyboard.press('Escape');
  await p.click('#approveAll'); await p.waitForFunction(() => /30\/30/.test(document.querySelector('#status').textContent));
  await p.click('#export'); await p.waitForFunction(() => /Đã xuất/.test(document.querySelector('#status').textContent), null, {timeout: 120000});
  await shot('08_review_exported');

  // queue
  await p.click('#newCase'); await p.waitForTimeout(500);
  await p.click('#scanWorkspaceRoot'); await p.waitForSelector('#rootScanConfirm', {state: 'visible'});
  await shot('09_root_scan_dialog');
  await p.click('#rootScanConfirm');
  await p.waitForFunction(() => /^5 file/.test(document.querySelector('#batchStatus').textContent));
  await shot('10_queue_waiting');
  await p.click('#batchStart');
  await p.waitForFunction(() => / 5 chờ duyệt/.test(document.querySelector('#batchStatus').textContent), null, {timeout: 600000, polling: 1000});
  await shot('11_queue_ready');
  await p.locator('#batchList > *').filter({hasText: 'phieu_scan'}).getByRole('button', {name: 'Mở / duyệt'}).click();
  await p.waitForFunction(() => /chưa duyệt/.test(document.querySelector('#status').textContent), null, {timeout: 60000});
  await p.waitForResponse(r => r.url().includes('/page/1?')).catch(() => {});
  await shot('12_queue_review_scan');
  await p.click('#approveAll'); await p.waitForFunction(() => /toàn bộ/.test(document.querySelector('#status').textContent));
  await p.click('#export'); await p.waitForFunction(() => /bàn giao/.test(document.querySelector('#status').textContent), null, {timeout: 120000});
  await shot('13_queue_after_release');
  await p.click('#wsRefresh').catch(() => {}); await p.waitForTimeout(2000);
  await shot('14_workspace_issues');
  await p.close();
  return shots;
}
