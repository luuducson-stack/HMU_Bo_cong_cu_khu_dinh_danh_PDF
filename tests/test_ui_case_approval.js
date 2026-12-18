// Run with Node's standard library: node test_ui_case_approval.js
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){const classes=new Set();return {children:[],textContent:'',classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined?!classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...children){this.children.push(...children)},setAttribute(k,v){this[k]=v},removeAttribute(k){delete this[k]},value:'',disabled:false,focus(){doc.activeElement=this}}}
const doc={getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)},querySelectorAll(){return []},createElement:element,createTextNode:t=>t};
const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){}},document:doc,
 setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:async()=>{throw Error('unexpected request')}});
let script=fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8');
script=script.slice(0,script.lastIndexOf("fetch('/state')"));vm.runInContext(script,ctx);

const run=code=>vm.runInContext(code,ctx),$=id=>run('$('+JSON.stringify(id)+')');
const text=node=>typeof node==='string'?node:(node.textContent||'')+(node.children||[]).map(text).join('\n');
const all=node=>[node,...(node.children||[]).flatMap(c=>typeof c==='string'?[]:all(c))];
const button=(node,label)=>all(node).find(n=>n.textContent===label);
const hidden=id=>$(id).classList.contains('hide');
const SCAN='Có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó';
const ready={index:1,name:'a.pdf',job_id:'ja',revision:2,pages:3,unreviewed:3,scan_pages:[],unselected:2,category:'READY_TO_APPROVE'};
const eye={index:2,name:'b.pdf',job_id:'jb',revision:1,pages:2,unreviewed:2,scan_pages:[2],unselected:0,category:'NEEDS_EYE'};
const done={index:3,name:'c.pdf',job_id:'jc',revision:5,pages:1,unreviewed:0,scan_pages:[],unselected:0,category:'APPROVED'};
const summaryOf=(digest,files)=>({digest,files,counts:{READY_TO_APPROVE:files.filter(f=>f.category==='READY_TO_APPROVE').length,NEEDS_EYE:files.filter(f=>f.category==='NEEDS_EYE').length,APPROVED:files.filter(f=>f.category==='APPROVED').length}});
let summary=summaryOf('d1',[ready,eye,done]),approval,calls=[];
ctx.fetch=async(path,opts)=>{
 calls.push({path,opts});
 if(path==='/case/approve')return approval();
 if(path.startsWith('/case/approval_summary'))return summary.error?{ok:false,json:async()=>summary}:{ok:true,json:async()=>structuredClone(summary)};
 return {ok:true,json:async()=>({jobs:[],coordinator:{active:0}})};
};
const refused=error=>async()=>({ok:false,json:async()=>({error})});
const asked=prefix=>calls.filter(c=>c.path.startsWith(prefix));
$('offlineModal').classList.add('hide');
const consent=name=>{$('caseReviewer').value=name;$('caseConsent').checked=true;run('syncCaseApproval()')};
const toasts=()=>text($('toastContainer'));
run("show=()=>{};opened=[];nav=[];openCaseFile=async i=>{opened.push(i)};navigate=n=>{nav.push(n)}");

(async()=>{
 // 1. the button exists only for an open folder case in local mode
 run("data={job_id:'j',revision:3,pages:[{}]};files=[{index:1,name:'a.pdf',job_id:'ja',reviewed:0,pages:3},{index:2,name:'b.pdf',job_id:'jb',reviewed:0,pages:2}];queueId=null;workspaceMode='local';working=false");
 run('syncCaseApproval()');
 assert.equal(hidden('caseApprove'),false);assert.equal($('caseApprove').disabled,false);
 run("queueId='q'");run('syncCaseApproval()');assert.equal(hidden('caseApprove'),true,'queue file');
 run("queueId=null;workspaceMode='batch'");run('syncCaseApproval()');assert.equal(hidden('caseApprove'),true,'batch mode');
 run("workspaceMode='local';files=[]");run('syncCaseApproval()');assert.equal(hidden('caseApprove'),true,'single PDF has no file list');
 run("files=[{index:1,name:'a.pdf',job_id:'ja',reviewed:0,pages:3},{index:2,name:'b.pdf',job_id:'jb',reviewed:0,pages:2}];data=null");run('syncCaseApproval()');assert.equal(hidden('caseApprove'),true,'no open job');
 run("data={job_id:'j',revision:3,pages:[{}]}");run('syncCaseApproval()');assert.equal(hidden('caseApprove'),false);
 run('working=true;syncCaseApproval()');assert.equal($('caseApprove').disabled,true,'locked while a task runs');
 run('setWorking(false)');assert.equal($('caseApprove').disabled,false,'setWorking(false) re-syncs the button');

 // 2. click -> summary request with job id -> dialog with counts, todo first, then files that need an eye
 await run("$('caseApprove').onclick()");
 assert.equal(asked('/case/approval_summary?job_id=j').length,1);
 assert.equal(hidden('caseApproveDialog'),false);
 assert.equal($('caseApproveText').textContent,'Sẽ duyệt 1/3 file (đánh dấu 3 trang chưa xem là đã duyệt). 1 file có trang scan/ảnh chụp chưa xem sẽ KHÔNG được duyệt: mở file, che tay rồi duyệt các trang đó. 1 file đã duyệt đủ.');
 const shown=text($('caseApproveList'));
 for(const part of ['a.pdf','3 trang chưa duyệt','2 vùng đề xuất đang bỏ chọn','b.pdf','trang scan 2'])assert.ok(shown.includes(part),part);
 assert.ok(shown.indexOf('a.pdf')<shown.indexOf('b.pdf'));
 assert.equal($('caseConsent').checked,false);assert.equal($('caseApproveConfirm').disabled,true);
 $('caseReviewer').value='B';run('syncCaseApproval()');assert.equal($('caseApproveConfirm').disabled,true,'one character is not a name');
 $('caseReviewer').value='BS A';$('caseReviewer').oninput();assert.equal($('caseApproveConfirm').disabled,true,'consent still missing');
 $('caseConsent').checked=true;$('caseConsent').onchange();assert.equal($('caseApproveConfirm').disabled,false);
 // 2b. "Mở" on a scan file closes the dialog and jumps to its first scan page
 await button($('caseApproveList'),'Mở').onclick();
 assert.equal(hidden('caseApproveDialog'),true);assert.deepEqual([...run('opened')],[2]);assert.deepEqual([...run('nav')],[1]);

 // 3. no request without a ticked consent; shortcuts locked and Escape cancels
 calls=[];
 await run("$('caseApprove').onclick()");consent('BS A');$('caseConsent').checked=false;
 await run('confirmCaseApproval()');assert.equal(asked('/case/approve').length,0);
 let prevented=0;
 ctx.key={code:'KeyS',ctrlKey:true,preventDefault(){prevented++}};
 run("saved=0;triggerShortcutButton=()=>{saved++};handleShortcutKeydown(key)");
 assert.equal(run('saved'),0);assert.equal(prevented,1);
 // Tab stays inside the dialog
 const c1=element(),c2=element(),c3=element();
 doc.querySelectorAll=sel=>sel.includes('#caseApproveDialog')?[c1,c2,c3]:[];
 doc.activeElement=c3;let tab=0;ctx.key={key:'Tab',preventDefault(){tab++}};run('handleShortcutKeydown(key)');
 assert.equal(doc.activeElement,c1);assert.equal(tab,1);
 ctx.key={key:'Tab',shiftKey:true,preventDefault(){tab++}};run('handleShortcutKeydown(key)');
 assert.equal(doc.activeElement,c3);
 doc.querySelectorAll=()=>[];
 ctx.key={code:'Escape',preventDefault(){}};run('handleShortcutKeydown(key)');
 assert.equal(hidden('caseApproveDialog'),true);
 $('caseApproveCancel').onclick();assert.equal(hidden('caseApproveDialog'),true);

 // 4. confirm: request body, no double submit, running state, no dismissal while running, result and toasts
 await run("$('caseApprove').onclick()");consent('BS A');
 let answer;approval=()=>new Promise(res=>{answer=res});calls=[];
 const first=run('confirmCaseApproval()'),second=run('confirmCaseApproval()');
 await new Promise(setImmediate);
 assert.equal(asked('/case/approve').length,1);
 const sent=asked('/case/approve')[0].opts;
 assert.equal(sent.method,'POST');
 assert.deepEqual(JSON.parse(sent.body),{job_id:'j',revision:3,reviewer:'BS A',consent:true,digest:'d1'});
 assert.ok($('busy').textContent.includes('Đang duyệt cả ca'));
 assert.equal($('caseApproveConfirm').textContent,'Đang duyệt…');
 assert.equal($('caseApproveDialog')['aria-busy'],'true');
 assert.equal($('caseApproveConfirm').disabled,true);assert.equal($('caseApprove').disabled,true);
 ctx.key={code:'Escape',preventDefault(){}};run('handleShortcutKeydown(key)');
 assert.equal(hidden('caseApproveDialog'),false,'Escape does not dismiss a running approval');
 answer({ok:true,json:async()=>({approved:1,skipped:[],scan_skipped:[{index:2,source_name:'b.pdf',reason:SCAN}],already:1,
  review:{job_id:'j',revision:4,pages:[{}]},files:[{index:1,name:'a.pdf',job_id:'ja',reviewed:3,pages:3},{index:2,name:'b.pdf',job_id:'jb',reviewed:0,pages:2}],queue_id:null,batch_case:true})});
 await first;await second;
 assert.equal(hidden('caseApproveDialog'),true);
 assert.equal(run('data.revision'),4,'the new state is accepted: the next save will not conflict');
 assert.equal(run('files[0].reviewed'),3);
 assert.equal($('caseApproveConfirm').textContent,'Đồng ý và duyệt cả ca');assert.equal($('busy').textContent,'');
 assert.equal($('caseApproveDialog')['aria-busy'],'false');
 assert.ok(toasts().includes('Đã duyệt 1 file trong ca. 1 file đã duyệt trước đó. Bấm "Xuất các PDF đã duyệt" để xuất.'));
 assert.ok(toasts().includes('Chưa duyệt 1 file: 1 file có trang scan/ảnh chụp cần che tay'));
 assert.ok(text($('folderResult')).includes('b.pdf — '+SCAN));
 assert.ok(button($('folderResult'),'Mở / duyệt'),'a skipped file can be opened from the result');

 // 4b. a file that failed is listed and reported as an error toast
 await run("$('caseApprove').onclick()");consent('BS A');
 approval=async()=>({ok:true,json:async()=>({approved:1,skipped:[{index:1,source_name:'a.pdf',reason:'Lỗi xử lý'}],scan_skipped:[],already:0,review:{job_id:'j',revision:5,pages:[{}]},files:[],queue_id:null})});
 await run('confirmCaseApproval()');
 assert.ok(toasts().includes('Chưa duyệt 1 file: 1 file lỗi'));assert.ok(text($('folderResult')).includes('a.pdf — Lỗi xử lý'));
 run("files=[{index:1,name:'a.pdf',job_id:'ja',reviewed:0,pages:3},{index:2,name:'b.pdf',job_id:'jb',reviewed:0,pages:2}]");

 // 5. refusal (digest changed): error toast, consent unticked, list reloaded and the dialog shows the new data
 summary=summaryOf('d1',[ready,eye,done]);
 await run("$('caseApprove').onclick()");consent('BS A');
 summary=summaryOf('d2',[ready,{...ready,index:4,name:'d.pdf',job_id:'jd'}]);
 approval=refused('Danh sách file trong ca đã thay đổi; xem lại danh sách rồi xác nhận lại');calls=[];
 await run('confirmCaseApproval()');
 assert.equal(asked('/case/approval_summary').length,1);
 assert.equal(hidden('caseApproveDialog'),false,'the dialog comes back with the new list');
 assert.equal(run('caseShownDigest'),'d2');assert.ok(text($('caseApproveList')).includes('d.pdf'));
 assert.equal($('caseConsent').checked,false);assert.equal($('caseApproveConfirm').disabled,true);
 assert.ok(toasts().includes('Danh sách file trong ca đã thay đổi'));
 ctx.key={code:'Escape',preventDefault(){}};run('handleShortcutKeydown(key)');

 // 6. nothing to approve: no dialog, a clear message each time
 summary=summaryOf('d3',[eye,done]);
 await run("$('caseApprove').onclick()");
 assert.equal(hidden('caseApproveDialog'),true);
 assert.ok(toasts().includes('Các file còn lại có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó.'));
 assert.ok(text($('folderResult')).includes('b.pdf — '+SCAN));
 summary=summaryOf('d4',[done,{...done,index:4,name:'e.pdf'}]);
 await run("$('caseApprove').onclick()");
 assert.equal(hidden('caseApproveDialog'),true);
 assert.ok(toasts().includes('Tất cả 2 file trong ca đã được duyệt. Bấm "Xuất các PDF đã duyệt" để xuất.'));

 // 7. summary request fails: error toast, nothing opens, the button works again
 summary={error:'Chỉ dùng cho ca thư mục đang mở (không phải hàng đợi)'};
 await run("$('caseApprove').onclick()");
 assert.equal(hidden('caseApproveDialog'),true);
 assert.ok(toasts().includes('Không tải được danh sách file của ca: Chỉ dùng cho ca thư mục đang mở'));
 assert.equal($('caseApprove').disabled,false);
 console.log('OK test_ui_case_approval');
})().catch(e=>{console.error(e);process.exitCode=1});
