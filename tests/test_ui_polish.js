// Run with Node's standard library: node test_ui_polish.js
// Small UI details: no internal file names in errors, no stale export message after a tab switch,
// keyboard-reachable lists, long paths and dialog labels in the stylesheet.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){const classes=new Set();return {children:[],textContent:'',classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined?!classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...children){this.children.push(...children)},setAttribute(k,v){this[k]=v},value:'',disabled:false,focus(){}}}
const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){}},
 document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)},querySelectorAll(){return []},createElement:element,createTextNode:t=>t},
 setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:async()=>({ok:true,json:async()=>({})})});
let script=fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8');script=script.slice(0,script.lastIndexOf("fetch('/state')"));vm.runInContext(script,ctx);
const run=code=>vm.runInContext(code,ctx),$=id=>run('$('+JSON.stringify(id)+')');

// 1. the working copy's internal name (source_private.pdf) never reaches the user: the real file name is shown, or none
run("files=[{index:1,name:'phieu_1.pdf',job_id:'j1',pages:1}];data={job_id:'j1',revision:0,pages:[]}");
ctx.err={category:'FILE_ERROR',message:'Chưa duyệt hết các trang',source_file:'source_private.pdf'};
assert.equal(run('formatErrorToast(err)'),'[Lỗi File: phieu_1.pdf] Chưa duyệt hết các trang');
run('data=null');
const noName=run('formatErrorToast(err)');
assert.ok(!noName.includes('source_private'),'no internal name without an open file either: '+noName);
assert.ok(noName.includes('Chưa duyệt hết các trang'));
ctx.err2={category:'FILE_ERROR',message:'PDF hỏng',source_file:'doc.pdf'};
assert.equal(run('formatErrorToast(err2)'),'[Lỗi File: doc.pdf] PDF hỏng','real names are kept');

// 2. the export message of the queue is not left on screen after switching to the other tab
// (with a file still open the tab switch does not rewrite the status line by itself: that is where the old text stayed)
run("workspaceMode='batch';data={job_id:'j1',revision:0,pages:[]}");
run("status('Đã xuất 10 PDF. Thư mục: C:/X Còn 0 file chưa đủ điều kiện.');exportStatusText=$('status').textContent");
run("setMode('local')");
assert.equal($('status').textContent,'','stale export message gone after the tab switch');
// any other status text is left alone
run("status('Đã duyệt 1/2 trang');setMode('batch')");
assert.equal($('status').textContent,'Đã duyệt 1/2 trang');

// 3. stylesheet and markup
const html=fs.readFileSync(path.join(__dirname,'..','ui','review.html'),'utf8'),css=fs.readFileSync(path.join(__dirname,'..','ui','review.css'),'utf8');
for(const id of ['caseApproveList','wsApproveList','rootScanList']){
 const tag=html.match(new RegExp('<div id="'+id+'"[^>]*>'))[0];
 assert.ok(/tabindex="0"/.test(tag)&&/role="region"/.test(tag)&&/aria-label="[^"]+"/.test(tag),id+' must be focusable so the keyboard can scroll it');
}
assert.ok(/\.workspace-paths[^{]*\{[^}]*overflow-wrap:\s*anywhere/.test(css),'long workspace paths wrap instead of widening the page');
assert.ok(/\.update-dialog label input:not\(\[type="?checkbox"?\]\)\s*\{[^}]*margin-left/.test(css),'label text does not touch its input');
console.log('OK test_ui_polish');
