async (page) => {
  // Queue throughput through the UI: scan Data_Root -> add 5 files -> run -> every file "Chờ duyệt". One side per run.
  const TARGETS = {old: 'http://127.0.0.1:8801', new: 'http://127.0.0.1:8802'}; // old: cây d9d4b39, new: cây đang làm
  const SIDE = 'old'; // 'old' hoặc 'new': chạy một lần cho mỗi bên rồi so kết quả
  const BASE = TARGETS[SIDE];
  const p = await page.context().newPage();
  await p.addInitScript(() => { window.confirm = () => true; window.alert = () => {}; window.prompt = () => 'Tester'; });
  await p.goto(BASE + '/');
  await p.waitForFunction(() => /Data_Root/.test(document.querySelector('#workspaceDataRoot')?.textContent || ''));
  let t0 = Date.now();
  await p.click('#scanWorkspaceRoot');
  await p.waitForSelector('#rootScanConfirm', {state: 'visible', timeout: 60000});
  const scan = Date.now() - t0;
  const scanText = (await p.textContent('#rootScanText')).trim();
  await p.click('#rootScanConfirm');
  await p.waitForFunction(() => /^5 file/.test(document.querySelector('#batchStatus').textContent), null, {timeout: 60000});
  t0 = Date.now();
  await p.click('#batchStart');
  const samples = [];
  let waitedForRam = 0;
  while (true) {
    const s = (await p.textContent('#batchStatus')).trim();
    if (/Chờ đủ RAM/.test(s)) waitedForRam += 1;
    const m = s.match(/(\d+) file · (\d+) đang chạy · (\d+) chờ duyệt/);
    if (m && +m[3] === 5) break;
    if (Date.now() - t0 > 600000) throw new Error('queue not done in 10 min: ' + s);
    samples.push(s);
    await p.waitForTimeout(1000);
  }
  const run = Date.now() - t0;
  const rows = await p.$$eval('#batchList > *', rs => rs.map(r => r.textContent.replace(/\s+/g, ' ').replace(/Mở \/ duyệt.*$/, '').trim()));
  await p.close();
  return {scan_ms: scan, scanText, queue_ms: run, seconds_waiting_for_ram: waitedForRam, rows};
}
