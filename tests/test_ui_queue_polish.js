// Run with Node's standard library: node test_ui_queue_polish.js
// Queue list details: which patient folder a row belongs to, a message when the list is empty,
// and error text a reviewer can read (no doubled backslashes, no internal working-copy path, no code location for file errors).
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){const classes=new Set();return {children:[],textContent:'',classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined?!classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...children){this.children.push(...children)},setAttribute(k,v){this[k]=v},value:'',disabled:false,focus(){}}}
const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){}},
 document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)},querySelectorAll(){return []},createElement:element,createTextNode:t=>t},
 setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:async()=>({ok:true,json:async()=>({})})});
let script=fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8');script=script.slice(0,script.lastIndexOf("fetch('/state')"));vm.runInContext(script,ctx);
const run=code=>vm.runInContext(code,ctx),$=id=>run('$('+JSON.stringify(id)+')');

// 1. a row names its patient folder (to_1.pdf exists in every patient folder)
run("currentWorkspace={data_root:'C:\\\\WS\\\\Data_Root'}");
const rowOf=r=>run('batchRow('+JSON.stringify({id:'q',pages:2,state:'NEEDS_REVIEW',...r})+')');
const label=r=>rowOf(r).children[1].textContent;
assert.equal(label({source_name:'to_1.pdf',source_path:'C:\\WS\\Data_Root\\2301_NGUYEN VAN AN\\to_1.pdf'}),'to_1.pdf (2301_NGUYEN VAN AN) · 2 trang · Chờ duyệt');
assert.equal(label({source_name:'b.pdf',source_path:'C:\\WS\\Data_Root\\2306_X\\x\\b.pdf'}),'b.pdf (2306_X/x) · 2 trang · Chờ duyệt','nested folders keep their path under Data_Root');
assert.equal(label({source_name:'loose.pdf',source_path:'C:\\WS\\Data_Root\\loose.pdf'}),'loose.pdf · 2 trang · Chờ duyệt','a PDF straight in Data_Root has no folder');
assert.equal(label({source_name:'a.pdf',source_path:'c:\\ws\\DATA_ROOT\\P\\a.pdf'}),'a.pdf (P) · 2 trang · Chờ duyệt','Windows paths compare without case');
assert.equal(label({source_name:'a.pdf',source_path:'E:\\HoSo\\CaA\\a.pdf'}),'a.pdf (CaA) · 2 trang · Chờ duyệt','outside the workspace the parent folder is named');
assert.equal(label({source_name:'a.pdf'}),'a.pdf · 2 trang · Chờ duyệt','no path, no folder');
assert.equal(rowOf({source_name:'to_1.pdf',source_path:'C:\\WS\\Data_Root\\P1\\to_1.pdf'}).children[0]['aria-label'],'Chọn to_1.pdf (P1)');
assert.equal(rowOf({source_name:'to_1.pdf',source_path:'C:\\WS\\Data_Root\\P1\\to_1.pdf'}).children[1].title,'C:\\WS\\Data_Root\\P1\\to_1.pdf','the full path is the tooltip');

// 2. an empty list says why
const rows=[{id:'a',state:'READY',source_name:'a.pdf',pages:1}];
run("batchRows="+JSON.stringify(rows)+";$('batchFilter').value='FAILED';renderBatch()");
assert.equal($('batchEmpty').classList.contains('hide'),false);
assert.ok($('batchEmpty').textContent.includes('Không có file nào ở trạng thái "Lỗi"'),$('batchEmpty').textContent);
assert.ok($('batchEmpty').textContent.includes('Tất cả'));
run("$('batchFilter').value='';renderBatch()");
assert.equal($('batchEmpty').classList.contains('hide'),true,'rows shown, no message');
assert.equal($('batchEmpty').textContent,'');
run("batchRows=[];renderBatch()");
assert.equal($('batchEmpty').classList.contains('hide'),true,'before the first load of the queue nothing is claimed');
run("batchLoaded=true;currentWorkspace=null;renderBatch()");
assert.ok($('batchEmpty').textContent.includes('Hàng đợi đang trống'));
assert.ok(!$('batchEmpty').textContent.includes('Quét Data_Root'));
run("currentWorkspace={data_root:'C:\\\\WS\\\\Data_Root'};renderBatch()");
assert.ok($('batchEmpty').textContent.includes('Quét Data_Root'));
run("batchRows="+JSON.stringify(rows)+";renderBatch()");
assert.equal($('batchEmpty').classList.contains('hide'),true);

// 3. error text
const internal="C:\\\\Users\\\\Admin\\\\jobs\\\\batch\\\\jobs\\\\ab12\\\\source_private.pdf";  // as the PDF library prints it: every backslash doubled
const fileErr={source_name:'bad.pdf',error:"PDF hỏng, trống hoặc có mật khẩu; cần kiểm tra nguồn. (Gốc lỗi: FileDataError: Failed to open file '"+internal+"'. <- FzErrorFormat: code=7: no objects found)",
 error_detail:{category:'FILE_ERROR',error_type:'FileDataError',root_cause:"FileDataError: Failed to open file '"+internal+"'. <- FzErrorFormat: code=7: no objects found",code_location:{file:'batch.py',line:180}}};
const shown=run('formatBatchRowError('+JSON.stringify(fileErr)+')');
assert.ok(!shown.includes('source_private'),'internal working copy hidden: '+shown);
assert.ok(!shown.includes('\\\\'),'no doubled backslashes: '+shown);
assert.ok(!shown.includes('@ batch.py'),'a file error is not a code bug: '+shown);
assert.ok(!/FileDataError:|FzErrorFormat:/.test(shown),'library class names are for developers: '+shown);
assert.ok(shown.includes('«bad.pdf»'),'the real file name replaces the internal path: '+shown);
assert.ok(shown.startsWith('PDF hỏng, trống hoặc có mật khẩu'));
// a code error keeps everything a developer needs
const codeErr={source_name:'x.pdf',error:'Worker stopped with exit 1',error_detail:{category:'CODE_ERROR',error_type:'RuntimeError',root_cause:'RuntimeError: boom',code_location:{file:'batch.py',line:441}}};
const code=run('formatBatchRowError('+JSON.stringify(codeErr)+')');
assert.ok(code.includes('RuntimeError: boom')&&code.includes('@ batch.py:441'),code);
// text with nothing to clean is untouched
assert.equal(run("formatBatchRowError({source_name:'a.pdf',error:'QC thất bại'})"),'QC thất bại');
// the same for the toast
const toast=run('formatErrorToast('+JSON.stringify({category:'FILE_ERROR',message:"Failed to open file '"+internal+"'.",source_file:'source_private.pdf',root_cause:"FileDataError: Failed to open file '"+internal+"'."})+",'bad.pdf')");
assert.ok(!toast.includes('source_private')&&!toast.includes('\\\\')&&!toast.includes('FileDataError:'),toast);
assert.ok(toast.startsWith('[Lỗi File: bad.pdf]'),toast);

// the toast says the message once; the root cause only adds what lies below it
const chain=run("formatErrorToast({category:'FILE_ERROR',message:'Không mở được PDF.',source_file:'bad.pdf',root_cause:'Không mở được PDF. <- Không đọc được nội dung PDF.'})");
assert.equal(chain,'[Lỗi File: bad.pdf] Không mở được PDF. · Gốc lỗi: Không đọc được nội dung PDF.');

// 4. markup: the message line exists, announced politely
const html=fs.readFileSync(path.join(__dirname,'..','ui','review.html'),'utf8');
assert.ok(/<p id="batchEmpty"[^>]*class="[^"]*\bhide\b[^"]*"[^>]*role="status"|<p id="batchEmpty"[^>]*role="status"[^>]*class="[^"]*\bhide\b/.test(html),'batchEmpty is hidden by default and role=status');
console.log('OK test_ui_queue_polish');
