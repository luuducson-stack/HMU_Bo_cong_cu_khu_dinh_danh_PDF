async (page) => {
  // Page load and API latency, old (8801) vs new (8802), runs alternated so machine load hits both alike.
  const TARGETS = {old: 'http://127.0.0.1:8801', new: 'http://127.0.0.1:8802'}; // old: cây d9d4b39, new: cây đang làm
  const ctx = page.context();
  const stats = a => { const s = [...a].sort((x, y) => x - y); const q = p => s[Math.min(s.length - 1, Math.floor(p * s.length))];
    return {n: s.length, median: +q(0.5).toFixed(1), p95: +q(0.95).toFixed(1), min: +s[0].toFixed(1), max: +s[s.length - 1].toFixed(1)}; };
  const load = {old: {dcl: [], load: [], ready: []}, new: {dcl: [], load: [], ready: []}};
  for (let i = 0; i < 12; i++) {
    for (const side of (i % 2 ? ['new', 'old'] : ['old', 'new'])) {
      const p = await ctx.newPage();
      await p.goto(TARGETS[side] + '/', {waitUntil: 'load'});
      // "ready": boot finished and the workspace paths are on screen
      await p.waitForFunction(() => /Data_Root/.test(document.querySelector('#workspaceDataRoot')?.textContent || ''), null, {timeout: 30000});
      const t = await p.evaluate(() => { const n = performance.getEntriesByType('navigation')[0]; return {dcl: n.domContentLoadedEventEnd, load: n.loadEventEnd, ready: performance.now()}; });
      if (i >= 2) { for (const k of ['dcl', 'load', 'ready']) load[side][k].push(t[k]); } // first 2 rounds = warm-up
      await p.close();
    }
  }
  const apis = ['/state', '/batch/status', '/workspace/state', '/ui/review.js', '/'];
  const api = {old: {}, new: {}};
  for (const path of apis) {
    for (const side of ['old', 'new']) api[side][path] = [];
    for (let i = 0; i < 40; i++) {
      for (const side of (i % 2 ? ['new', 'old'] : ['old', 'new'])) {
        const t0 = Date.now();
        const r = await ctx.request.get(TARGETS[side] + path);
        await r.body();
        const ms = Date.now() - t0;
        if (!r.ok()) throw new Error(side + path + ' ' + r.status());
        if (i >= 5) api[side][path].push(ms);
      }
    }
  }
  const out = {load: {}, api: {}};
  for (const side of ['old', 'new']) {
    out.load[side] = Object.fromEntries(Object.entries(load[side]).map(([k, v]) => [k, stats(v)]));
    out.api[side] = Object.fromEntries(Object.entries(api[side]).map(([k, v]) => [k, stats(v)]));
  }
  return out;
}
