async (page) => {
  // One 30-page native PDF through the "Ca đang mở" screen: open (prepare), flip 10 pages, approve all, official export.
  // 3 runs per side on separate copies of the same file, sides alternated.
  const TARGETS = {old: 'http://127.0.0.1:8801', new: 'http://127.0.0.1:8802'}; // old: cây d9d4b39, new: cây đang làm
  // Thư mục make_data.py đã dựng. Trên Linux (run.mjs) đặt HMU_E2E_DATA_DIR; trong Playwright MCP sửa hằng này trước khi chạy.
  const DATA_DIR = (typeof process !== 'undefined' && process.env.HMU_E2E_DATA_DIR) || 'SET_DATA_DIR\\';
  if (DATA_DIR.startsWith('SET_')) throw new Error('Set DATA_DIR to the folder made by make_data.py (see tests/e2e/README.md)');
  // Ghép đường dẫn theo kiểu của DATA_DIR: 'C:\\x' dùng \, '/tmp/x' dùng /; dấu cuối của DATA_DIR không bắt buộc.
  const SEP = DATA_DIR.includes('/') ? '/' : '\\';
  const dataPath = (...parts) => [DATA_DIR.replace(/[\\/]+$/, ''), ...parts].join(SEP);
  const ctx = page.context();
  const res = {old: [], new: []};
  for (let i = 1; i <= 3; i++) {
    for (const side of (i % 2 ? ['old', 'new'] : ['new', 'old'])) {
      const p = await ctx.newPage();
      await p.addInitScript(() => { window.confirm = () => true; window.alert = () => {}; window.prompt = () => 'Tester'; });
      await p.goto(TARGETS[side] + '/');
      await p.waitForFunction(() => /Data_Root/.test(document.querySelector('#workspaceDataRoot')?.textContent || ''));
      await p.waitForTimeout(800);
      if (await p.isVisible('#newCase')) { await p.click('#newCase'); await p.waitForSelector('#localPath', {state: 'visible'}); }
      await p.fill('#localPath', dataPath('singles', side + '_' + i + '.pdf'));
      let t0 = Date.now();
      const firstImg = p.waitForResponse(r => r.url().includes('/page/1?'), {timeout: 120000});
      await p.click('#loadPath');
      await p.waitForFunction(() => /\/\s*30/.test(document.querySelector('#pageTotal')?.textContent || ''), null, {timeout: 120000});
      await firstImg;
      const open = Date.now() - t0;
      const flips = [];
      for (let n = 2; n <= 11; n++) {
        // Dwell 400 ms like a reviewer (lets the in-memory prefetch of the new build finish), then time click -> new image painted:
        // img 'load' of the new page, then the next animation frame. Works with and without a /page/n request (cache hit).
        await p.waitForTimeout(400);
        flips.push(await p.evaluate(() => new Promise((resolve, reject) => {
          const timeout = setTimeout(() => reject(new Error('page image not painted')), 30000);
          const t0 = performance.now();
          img.addEventListener('load', () => requestAnimationFrame(() => { clearTimeout(timeout); resolve(performance.now() - t0); }), {once: true});
          document.getElementById('next').click();
        })));
      }
      t0 = Date.now();
      await p.click('#approveAll');
      await p.waitForFunction(() => /30\/30/.test(document.querySelector('#status').textContent), null, {timeout: 60000});
      const approve = Date.now() - t0;
      t0 = Date.now();
      await p.click('#export');
      await p.waitForFunction(() => /Đã xuất/.test(document.querySelector('#status').textContent), null, {timeout: 180000});
      const exp = Date.now() - t0;
      res[side].push({open, flip_median: flips.sort((a, b) => a - b)[5], flips_ms: flips.map(x => Math.round(x)), flip_max: Math.max(...flips), approve, export: exp,
        status: (await p.textContent('#status')).trim()});
      await p.close();
    }
  }
  return res;
}
