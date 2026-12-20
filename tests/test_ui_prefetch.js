// Run with Node's standard library: node tests/test_ui_prefetch.js
// Adjacent page images are prefetched into tab memory; the cache must never show another file's page.
const vm = require('node:vm');
const assert = require('node:assert/strict');

const elements = new Map();
function element() {
  const classes = new Set();
  return {
    children: [], dataset: {}, value: '', disabled: false, textContent: '',
    classList: { add(x) { classes.add(x); }, remove(x) { classes.delete(x); }, toggle(x, on) { if (on === undefined ? !classes.has(x) : on) classes.add(x); else classes.delete(x); }, contains(x) { return classes.has(x); } },
    getContext() { return { drawImage() {} }; },
    replaceChildren(...nodes) { this.children = nodes; }, append(...nodes) { this.children.push(...nodes); },
    setAttribute(k, v) { this[k] = v; }, focus() {},
  };
}

const requests = [];   // every fetch URL
const held = [];       // {url, release(resp)} for held requests
let hold = null;       // predicate(url) -> true to hold the response until released
let failNext = null;   // predicate(url) -> 'status' | 'throw' | null
let nextBlob = 0, nextUrl = 0;
const made = [], revoked = [];

const okResponse = () => ({ ok: true, status: 200, blob: async () => ({ id: ++nextBlob }) });
const ctx = vm.createContext({
  console, structuredClone, Image: class {}, window: { addEventListener() {} },
  document: { getElementById(id) { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); }, querySelectorAll() { return []; }, createElement: element, createTextNode: t => t },
  setTimeout() { return 1; }, clearTimeout() {}, requestAnimationFrame() {},
  URL: { createObjectURL: () => { const u = 'blob:' + (++nextUrl); made.push(u); return u; }, revokeObjectURL: u => revoked.push(u) },
  fetch: (url) => {
    if (!String(url).startsWith('/page/')) return Promise.reject(new Error('other: ' + url));
    requests.push(url);
    const fail = failNext && failNext(url);
    if (fail === 'throw') return Promise.reject(new TypeError('Failed to fetch'));
    if (fail === 'status') return Promise.resolve({ ok: false, status: 500, blob: async () => ({}) });
    if (hold && hold(url)) return new Promise(res => held.push({ url, release: () => res(okResponse()) }));
    return Promise.resolve(okResponse());
  },
});
let script = require('./ui_source.js')();
script = script.slice(0, script.lastIndexOf("fetch('/state')"));
vm.runInContext(script, ctx);

const run = code => vm.runInContext(code, ctx);
const tick = () => new Promise(r => setImmediate(r));
const pages = n => Array.from({ length: n }, (_, i) => ({ page: i + 1, width: 100, height: 100, reviewed: false, manual_rects: [], proposals: [], note: '' }));
const open = (job, rev, n = 10, pn = 0) => run(`data={job_id:'${job}',revision:${rev},pages:${JSON.stringify(pages(n))},watermarks_removed:[],ocr_pages_count:0};files=[];queueId=null;previewOutput=false;pn=${pn};show()`);
const go = n => run(`pn=${n - 1};show()`);
const src = () => run('img.src');
const reqPages = () => requests.map(u => Number(/\/page\/(\d+)/.exec(u)[1]));
const reset = () => { requests.length = 0; held.length = 0; hold = null; failNext = null; made.length = 0; revoked.length = 0; };
const cacheSize = () => run('pageImageCache.size');
const url = (job, p) => `/page/${p}?job_id=${job}`;

(async () => {
  // Opening page 1 prefetches pages 2 and 3 (page 0 does not exist).
  open('j1', 1);
  await tick();
  assert.deepEqual(reqPages().sort(), [2, 3], 'page 1 must prefetch /page/2 and /page/3 only');
  assert.equal(src(), url('j1', 1), 'the first page is not cached yet and loads from the server URL');

  // Page 2 comes from the cache with no new /page/2 request; the window moves to 1, 3 (cached), 4.
  requests.length = 0;
  go(2);
  await tick();
  assert.ok(src().startsWith('blob:'), 'page 2 must show from cache');
  assert.deepEqual(reqPages().sort(), [1, 4], 'only the pages missing from the window are fetched, never /page/2 again');

  // (a)/(b) a response that arrives after the user opened another file never fills the new cache or shows.
  reset();
  open('A', 1);                       // prefetch 2 and 3 of A
  await tick();
  reset();
  hold = () => true;
  go(5);                              // 4, 6, 7 of A in flight
  open('B', 1);                       // other file
  held.filter(h => h.url.includes('job_id=A')).forEach(h => h.release());
  await tick(); await tick();
  assert.equal(run('pageImageCache.size') <= 3, true);
  assert.ok(![...run('[...pageImageCache.keys()]')].some(k => k.startsWith('A|')), 'late replies of file A must not enter the cache');
  assert.equal(src(), url('B', 1), 'the screen keeps file B');
  assert.equal(made.length, 0 + [...run('[...pageImageCache.keys()]')].length, 'no blob URL is created for ignored replies');

  // (b) switching job revokes every URL and empties the cache.
  reset();
  open('C', 1);
  await tick();
  assert.equal(cacheSize(), 2);
  const urls = [...run('[...pageImageCache.values()]')];
  hold = () => true;                  // new job's prefetch stays in flight
  open('D', 1);
  assert.equal(cacheSize(), 0, 'a new job_id empties the cache');
  assert.deepEqual(revoked.slice().sort(), urls.slice().sort(), 'every URL of the old job is revoked');

  // A revision bump alone (every save) keeps the cache: the page image does not depend on it.
  reset();
  open('E', 1);
  await tick();
  go(2);                              // page 2 from cache; window now 1, 3 (cached), 4
  await tick();
  const shownBlob = src();
  assert.ok(shownBlob.startsWith('blob:'));
  const sizeBefore = cacheSize();
  requests.length = 0;
  run('data.revision=2');             // what a save does
  assert.equal(cacheSize(), sizeBefore, 'a new revision keeps the cache');
  go(3);                              // the next flip after the save
  await tick();
  assert.ok(src().startsWith('blob:'), 'the next page after a save comes from the cache');
  assert.ok(!reqPages().includes(3), 'no new request for a cached page after a revision bump');
  assert.deepEqual(revoked, [], 'a revision bump revokes nothing, the displayed image included');

  // An in-flight reply that arrives after a revision bump is still stored (same job).
  reset();
  hold = () => true;
  open('F', 1);
  run('data.revision=2');
  held.forEach(h => h.release());
  await tick(); await tick();
  assert.equal(cacheSize(), 2, 'replies for the same job survive a revision bump');

  // (c) the cache never exceeds 6 entries and never revokes the image on screen; eviction is LRU.
  reset();
  open('G', 1, 30);
  await tick();
  let maxSize = 0;
  for (let p = 2; p <= 20; p++) {
    go(p);
    await tick();
    maxSize = Math.max(maxSize, cacheSize());
    const shown = src();
    assert.ok(!revoked.includes(shown), `page ${p}: the displayed URL was revoked`);
  }
  assert.ok(maxSize <= 6, 'cache holds at most 6 entries, saw ' + maxSize);
  // direct store test: over-fill with the displayed entry being the oldest
  reset();
  open('H', 1, 30);
  await tick();
  go(2);                              // displays cached page 2, the oldest entries are 2 and 3
  await tick();
  const shownKey = run('pageImageShown');
  const shownUrl = run('pageImageCache.get(pageImageShown)');
  for (let p = 10; p < 16; p++) run(`pageImageStore(pageImageOwner+'|${p}',{})`);
  assert.equal(cacheSize(), 6);
  assert.ok(run(`pageImageCache.has('${shownKey}')`) && !revoked.includes(shownUrl), 'the entry on screen survives eviction');
  // LRU: touching an entry (showing it) moves it behind older ones
  const keysBefore = run('[...pageImageCache.keys()]');
  assert.equal(keysBefore.indexOf(shownKey), 0, 'the displayed entry is the oldest');
  run(`pageImageStore(pageImageOwner+'|20',{})`);
  assert.ok(run(`pageImageCache.has('${shownKey}')`), 'still protected as the oldest');
  assert.equal(cacheSize(), 6);
  go(2);                              // use (touch) the cached page 2 again
  const keysAfter = run('[...pageImageCache.keys()]');
  assert.equal(keysAfter[keysAfter.length - 1], shownKey, 'showing a cached page makes it the most recently used');

  // (d) only pages 1..N, nothing cached or in flight is requested twice.
  reset();
  open('I', 1, 3, 2);                 // last page of 3: window is 2, (4 and 5 do not exist)
  await tick();
  assert.deepEqual(reqPages(), [2], 'last page only prefetches the previous page');
  reset();
  open('J', 1, 1);
  await tick();
  assert.deepEqual(reqPages(), [], 'a one-page file prefetches nothing');
  reset();
  open('K', 1);
  await tick();
  requests.length = 0;
  run('prefetchAround(1)');
  await tick();
  assert.deepEqual(reqPages(), [], 'pages already cached are not requested again');
  reset();
  hold = () => true;
  open('L', 1);
  run('prefetchAround(1);prefetchAround(1)');
  assert.deepEqual(reqPages().sort(), [2, 3], 'pages already in flight are not requested again');

  // (e) failed or aborted fetches fall back silently and leave no half entry.
  for (const mode of ['throw', 'status']) {
    reset();
    failNext = () => mode;
    open('M' + mode, 1);
    await tick(); await tick();
    assert.equal(cacheSize(), 0, mode + ': no entry after a failed fetch');
    assert.equal(run('pageImageLoading.size'), 0, mode + ': no stuck in-flight mark');
    failNext = null;
    go(2);
    assert.equal(src(), url('M' + mode, 2), mode + ': falls back to the normal page URL');
    await tick();
  }

  // (f) deliverable preview never uses the cache.
  reset();
  open('N', 1);
  await tick();
  assert.ok(run('pageImageCache.size') > 0);
  requests.length = 0;
  run("queueId='q1';previewOutput=true;pn=1;show()");
  await tick();
  assert.equal(src(), '/batch/preview?queue_id=q1&revision=1&page=2', 'preview mode loads the output preview URL, not a cached blob');
  assert.deepEqual(requests, [], 'preview mode prefetches nothing');
  run('previewOutput=false;queueId=null');

  // (g) rapid flipping shows the last requested page and never duplicates an in-flight request.
  reset();
  hold = () => true;
  open('P', 1, 30);
  [2, 3, 4, 5, 6].forEach(go);
  assert.equal(src(), url('P', 6), 'the last requested page is on screen');
  assert.equal(new Set(requests).size, requests.length, 'no duplicate request while one is in flight');
  held.forEach(h => h.release());
  await tick(); await tick();
  assert.equal(src(), url('P', 6), 'late replies do not change what is shown');
  assert.ok(cacheSize() <= 6);

  console.log('ui prefetch tests passed');
})().catch(e => { console.error(e); process.exit(1); });
