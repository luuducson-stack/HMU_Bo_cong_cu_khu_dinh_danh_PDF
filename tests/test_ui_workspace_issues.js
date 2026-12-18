// Run with Node's standard library: node test_ui_workspace_issues.js
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){const classes=new Set();return {children:[],textContent:'',classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined?!classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...children){this.children.push(...children)},setAttribute(k,v){this[k]=v},value:'',disabled:false,focus(){}}}
const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){}},
 document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)},querySelectorAll(){return []},createElement:element,createTextNode:t=>t},
 setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:async()=>{throw Error('unexpected request')}});
let script=fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8');
script=script.slice(0,script.lastIndexOf("fetch('/state')"));vm.runInContext(script,ctx);

const run=code=>vm.runInContext(code,ctx),$=id=>run('$('+JSON.stringify(id)+')');
const text=node=>typeof node==='string'?node:(node.textContent||'')+(node.children||[]).map(text).join('\n');
const all=node=>[node,...(node.children||[]).flatMap(c=>typeof c==='string'?[]:all(c))];
const button=(node,label)=>all(node).find(n=>n.textContent===label);
const counts={BLOCKED:1,NOT_EXPORTABLE:0,NEEDS_EYE:0,RUNNING:0,READY_TO_APPROVE:2,RELEASED:0};
const blocked={id:'b',source_name:'b.pdf',folder:'F',category:'BLOCKED',state:'NEEDS_REVIEW',issues:[{id:'f1',page:2,kind:'PATIENT_NAME',reason:'visible_output_candidate'},{id:'unreadable:3',page:3,kind:'OCR_UNREADABLE',reason:'unreadable_page'}],scan_pages:[],reason:''};
const scan={...blocked,id:'s',source_name:'s.pdf',category:'NEEDS_EYE',issues:[],scan_pages:[4]};
let list={digest:'d1',counts,files:[blocked],patterns:[]},approval,calls=[];
ctx.fetch=async(path,opts)=>{
 calls.push({path,opts});
 if(path==='/batch/approve_workspace')return approval();
 const body=path==='/batch/workspace_issues'?list:{jobs:[],coordinator:{active:0}};
 return {ok:true,json:async()=>structuredClone(body)};
};
const ok=body=>async()=>({ok:true,json:async()=>body}),refused=error=>async()=>({ok:false,json:async()=>({error})});
$('offlineModal').classList.add('hide');
const asked=path=>calls.filter(c=>c.path===path);
const consent=name=>{$('wsReviewer').value=name;$('wsConsent').checked=true;run('updateApproveButton()')};

(async()=>{
 // 1. summary and enabled approve button
 await run('loadWorkspaceIssues()');
 assert.ok($('wsIssuesSummary').textContent.includes('Bị chặn: 1'));
 assert.equal($('wsApprove').disabled,false);

 // 2. running files lock approval, even after setWorking re-enables every control
 list={...list,counts:{...counts,RUNNING:2}};
 await run('loadWorkspaceIssues()');
 assert.equal($('wsApprove').disabled,true);
 assert.ok($('wsApproveHint').textContent.includes('Còn 2 file chờ hoặc đang xử lý'));
 run('setWorking(false)');
 assert.equal($('wsApprove').disabled,true);
 list={...list,counts,files:[]};
 await run('loadWorkspaceIssues()');
 assert.equal($('wsApprove').disabled,true);
 assert.equal($('wsApproveHint').textContent,'Không có file nào để duyệt.');
 list={...list,files:[scan]};
 await run('loadWorkspaceIssues()');
 assert.equal($('wsApprove').disabled,true);
 assert.ok($('wsApproveHint').textContent.includes('che tay'));

 // list: chips, pattern only from 3 files, server strings stay text, crop once and never for unreadable pages
 const hostile={...blocked,id:'n',source_name:'<img src=x>.pdf',category:'NOT_EXPORTABLE',state:'FAILED',issues:[],scan_pages:[],reason:'Lỗi xử lý'};
 list={digest:'d1',counts:{...counts,NOT_EXPORTABLE:1},files:[blocked,scan,hostile],patterns:[{kind:'PATIENT_NAME',reason:'r3',files:3},{kind:'EMAIL',reason:'r2',files:2}]};
 await run('loadWorkspaceIssues()');
 const shown=text($('wsIssuesList'));
 for(const part of ['b.pdf','F','tr.2 Tên bệnh nhân','trang scan 4','<img src=x>.pdf','Lỗi xử lý'])assert.ok(shown.includes(part),part);
 assert.equal(text($('wsPatterns')).trim(),'Tên bệnh nhân · r3 — 3 file (nhiều file cùng mẫu: có thể là lỗi nhận diện)');
 const crop=button($('wsIssuesList'),'Xem vùng');crop.onclick();crop.onclick();
 assert.deepEqual(all($('wsIssuesList')).filter(n=>n.src).map(n=>n.src),['/batch/issue_crop?queue_id=b&finding_id=f1']);
 run("openBatch=async id=>{queueId=id};navigated=null;navigate=n=>{navigated=n}");
 await button($('wsIssuesList'),'Mở').onclick();
 assert.equal(run('navigated'),1);
 run('queueId=null');

 // 3. consent and name are both required
 run('openWorkspaceApproval()');
 assert.equal($('wsApproveDialog').classList.contains('hide'),false);
 assert.equal($('wsApproveConfirm').disabled,true);
 assert.equal($('wsApproveText').textContent,'Sẽ duyệt 1 file. 1 file còn cảnh báo sẽ được ghi là đã chấp nhận và vẫn được xuất dù CHƯA chắc che sạch. 1 file không xuất được sẽ bị bỏ qua. 1 file có trang scan/ảnh chụp chưa xem sẽ KHÔNG được duyệt: mở file, che tay rồi duyệt các trang đó.');
 assert.ok(text($('wsApproveList')).includes('tr.2 Tên bệnh nhân'));
 $('wsReviewer').value='BS A';run('updateApproveButton()');
 assert.equal($('wsApproveConfirm').disabled,true);
 await run('confirmWorkspaceApproval()');
 assert.equal(asked('/batch/approve_workspace').length,0,'no request without a ticked consent');
 consent('BS A');
 assert.equal($('wsApproveConfirm').disabled,false);

 // a list that changes under the open dialog is redrawn and must be consented again
 list={...list,digest:'d2'};
 await run('loadWorkspaceIssues()');
 assert.equal($('wsConsent').checked,false);
 assert.equal($('wsApproveConfirm').disabled,true);
 list={...list,digest:'d1'};
 await run('loadWorkspaceIssues()');

 // no scan sentence when no file to approve has scan pages
 const seen=list;
 list={...list,digest:'d3',files:[blocked,hostile]};
 await run('loadWorkspaceIssues()');
 assert.ok($('wsApproveText').textContent.endsWith('sẽ bị bỏ qua.'));
 list=seen;
 await run('loadWorkspaceIssues()');

 // nothing to accept and nothing to skip: no "0 file ..." sentences
 const clean={...blocked,id:'c',source_name:'c.pdf',category:'READY_TO_APPROVE',issues:[],scan_pages:[]};
 list={...list,digest:'d4',counts:{...counts,BLOCKED:0,READY_TO_APPROVE:1},files:[clean]};
 await run('loadWorkspaceIssues()');  // the dialog is open: a changed list redraws it
 assert.equal($('wsApproveText').textContent,'Sẽ duyệt 1 file. Không file nào còn cảnh báo.');
 list=seen;
 await run('loadWorkspaceIssues()');

 // global shortcuts are locked while open; Escape cancels
 let prevented=0;
 ctx.key={code:'KeyS',ctrlKey:true,preventDefault(){prevented++}};
 run("saved=0;triggerShortcutButton=()=>{saved++};handleShortcutKeydown(key)");
 assert.equal(run('saved'),0);assert.equal(prevented,1);
 ctx.key={code:'Escape',preventDefault(){}};run('handleShortcutKeydown(key)');
 assert.equal($('wsApproveDialog').classList.contains('hide'),true);

 // 4. request body, no double submit, no dismissal while running, skipped files reported
 run('openWorkspaceApproval()');consent('BS A');
 let answer;approval=()=>new Promise(res=>{answer=res});
 const first=run('confirmWorkspaceApproval()'),second=run('confirmWorkspaceApproval()');
 await new Promise(setImmediate);
 assert.equal(asked('/batch/approve_workspace').length,1);
 const sent=asked('/batch/approve_workspace')[0].opts;
 assert.equal(sent.method,'POST');
 assert.deepEqual(JSON.parse(sent.body),{reviewer:'BS A',consent:true,digest:'d1'});
 run('setWorking(false);handleShortcutKeydown(key)');
 assert.equal($('wsApproveConfirm').disabled,true);
 assert.equal($('wsApproveDialog').classList.contains('hide'),false);
 run("opened=[];openBatch=async id=>{opened.push(id)};queueId='q';dirty=false");
 calls=[];
 answer({ok:true,json:async()=>({approved:1,accepted_files:[{id:'b'}],skipped:[{id:'n',source_name:'n.pdf',reason:'Lỗi xử lý'}],report:'R.md'})});
 await first;await second;
 assert.equal($('wsApproveDialog').classList.contains('hide'),true);
 const toast=text($('toastContainer'));
 assert.ok(toast.includes('Đã duyệt 1 file (1 file chấp nhận cảnh báo). Danh sách: R.md. Bấm "Xuất các PDF đã duyệt" để xuất.'));
 assert.ok(toast.includes('n.pdf — Lỗi xử lý'));
 assert.ok(text($('batchResult')).includes('n.pdf — Lỗi xử lý'));
 assert.equal(asked('/batch/status').length,1);assert.equal(asked('/batch/workspace_issues').length,1);
 assert.deepEqual([...run('opened')],['q'],'the open job is reloaded to get its new revision');

 // ...but unsaved edits made while the request ran are never overwritten
 run('opened=[];openWorkspaceApproval()');consent('BS A');
 approval=()=>new Promise(res=>{answer=res});
 const third=run('confirmWorkspaceApproval()');
 await new Promise(setImmediate);
 run('dirty=true');
 answer({ok:true,json:async()=>({approved:1,accepted_files:[],skipped:[],report:'R.md'})});
 await third;
 assert.deepEqual([...run('opened')],[]);
 run('dirty=false');
 // no warning accepted: the record is called a record, not a list of accepted warnings
 assert.ok(text($('toastContainer')).includes('Đã duyệt 1 file, không có cảnh báo nào cần chấp nhận. Biên bản duyệt: R.md. Bấm "Xuất các PDF đã duyệt" để xuất.'));

 // 5. refusal reloads the list and unticks consent
 run('openWorkspaceApproval()');consent('BS A');
 approval=refused('Danh sách cảnh báo đã thay đổi; xem lại danh sách rồi xác nhận lại');
 calls=[];
 await run('confirmWorkspaceApproval()');
 assert.equal(asked('/batch/workspace_issues').length,1);
 assert.equal($('wsConsent').checked,false);
 assert.equal($('wsApproveConfirm').disabled,true);
 assert.deepEqual([...run('opened')],[],'a refused approval reopens nothing');

 // a retried job is not auto-opened under the dialog; it opens once the dialog is closed
 run("queueId=null;retryingIds.add('r')");
 const normal=ctx.fetch;
 ctx.fetch=async(path,opts)=>path==='/batch/status'?{ok:true,json:async()=>({jobs:[{id:'r',source_name:'r.pdf',pages:1,state:'NEEDS_REVIEW'}],coordinator:{active:0}})}:normal(path,opts);
 run('openWorkspaceApproval()');
 await run('refreshBatch()');
 assert.deepEqual([...run('opened')],[]);
 run('closeWorkspaceApproval()');
 await run('refreshBatch()');
 assert.deepEqual([...run('opened')],['r']);
 ctx.fetch=normal;

 // reload triggers: entering batch mode, and the queue going from busy to idle
 run("currentWorkspace=null;setMode('local')");calls=[];run("setMode('batch')");
 assert.equal(asked('/batch/workspace_issues').length,0);
 run("currentWorkspace={};setMode('local');setMode('batch')");
 assert.equal(asked('/batch/workspace_issues').length,1);
 run("setMode('batch')");
 assert.equal(asked('/batch/workspace_issues').length,1,'same mode again fetches nothing');
 const base=ctx.fetch;
 ctx.fetch=async(path,opts)=>path==='/workspace/init'?{ok:true,json:async()=>({workspace_name:'W'})}:base(path,opts);
 $('workspaceName').value='W';
 calls=[];await run("$('initWorkspace').onclick()");
 assert.equal(asked('/batch/workspace_issues').length,1,'connecting a workspace in batch mode reloads');
 run("setMode('local')");calls=[];await run("$('initWorkspace').onclick()");
 assert.equal(asked('/batch/workspace_issues').length,0);
 run("setMode('batch')");
 ctx.fetch=base;
 calls=[];run('lastCoordinator={active:2}');await run('refreshBatch()');await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,1);

 // the counters follow the queue: an export, an error or a delete changes the file states while nothing runs
 const queue=(jobs,active=0)=>{ctx.fetch=async(path,opts)=>path==='/batch/status'?{ok:true,json:async()=>({jobs,coordinator:{active}})}:base(path,opts)};
 const job=state=>({id:'x',source_name:'x.pdf',pages:1,state,updated:1});
 queue([job('NEEDS_REVIEW')]);await run('refreshBatch()');
 calls=[];queue([job('NEEDS_REVIEW')]);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,0,'same states, same counters');
 queue([job('READY')]);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,1,'exported: states changed, counters reload');
 queue([job('FAILED')]);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,2,'an error that appeared outside a run reloads too');
 queue([]);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,3,'a deleted row reloads');
 queue([job('QUEUED')],1);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,3,'while files run nothing reloads (it follows when they stop)');
 queue([job('NEEDS_REVIEW')],0);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,4,'one reload when the run stops, not two');
 run("setMode('local')");calls=[];
 queue([job('READY')]);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,0,'the other tab does not need them');
 run("setMode('batch')");calls=[];
 run("currentWorkspace=null");queue([job('FAILED')]);await run('refreshBatch()');
 assert.equal(asked('/batch/workspace_issues').length,0,'no workspace, no counters');
 run("currentWorkspace={}");
 ctx.fetch=base;

 // a failed load never leaves an approvable stale list
 ctx.fetch=refused('Chưa khởi tạo workspace');
 await run('loadWorkspaceIssues()');
 assert.equal($('wsApprove').disabled,true);
 assert.ok($('wsIssuesSummary').textContent.includes('Chưa khởi tạo workspace'));
 assert.equal($('wsApproveDialog').classList.contains('hide'),true);
 ctx.fetch=ok({});
 await run('loadWorkspaceIssues()');
 assert.equal($('wsApprove').disabled,true,'a 200 body without a list is a failed load');
 console.log('OK test_ui_workspace_issues');
})().catch(e=>{console.error(e);process.exitCode=1});
