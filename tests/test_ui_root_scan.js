// Run with Node's standard library: node test_ui_root_scan.js
// Quét Data_Root (chỉ ca chưa xuất) and the "already exported" messages of the batch export.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const elements=new Map();
function element(){const classes=new Set();return {children:[],textContent:'',classList:{add(x){classes.add(x)},remove(x){classes.delete(x)},toggle(x,on){if(on===undefined?!classes.has(x):on)classes.add(x);else classes.delete(x)},contains(x){return classes.has(x)}},getContext(){return {}},dataset:{},replaceChildren(...nodes){this.children=nodes},append(...children){this.children.push(...children)},setAttribute(k,v){this[k]=v},value:'',disabled:false,focus(){this.focused=true}}}
const ctx=vm.createContext({console,structuredClone,Image:class {},window:{addEventListener(){}},
 document:{getElementById(id){if(!elements.has(id))elements.set(id,element());return elements.get(id)},querySelectorAll(){return []},createElement:element,createTextNode:t=>t},
 setTimeout(){return 1},clearTimeout(){},requestAnimationFrame(){},fetch:async()=>{throw Error('unexpected request')}});
let script=fs.readFileSync(path.join(__dirname,'..','ui','review.js'),'utf8');
script=script.slice(0,script.lastIndexOf("fetch('/state')"));vm.runInContext(script,ctx);

const run=code=>vm.runInContext(code,ctx),$=id=>run('$('+JSON.stringify(id)+')');
const text=node=>typeof node==='string'?node:(node.textContent||'')+(node.children||[]).map(text).join('\n');
const toasts=()=>$('toastContainer').children;
const toastWith=(part,type)=>toasts().find(t=>t.textContent.includes(part)&&(!type||t.classList.contains(type)));
const hidden=id=>$(id).classList.contains('hide');
const ok=body=>async()=>({ok:true,json:async()=>body}),refused=error=>async()=>({ok:false,json:async()=>({error})});
const ROOT='C:/WS/Data_Root';
const folder=(name,status,total,existing)=>({name,status,total,existing,missing:total-existing});
const plan=(counts={},extra={})=>({data_root:ROOT,data_deidentified:'C:/WS/Data_Deidentified',queued:0,
 folders:[folder('BN_done_1','DONE',2,2),folder('BN_done_2','DONE',1,1),folder('BN_empty','EMPTY_TARGET',1,0),folder('BN_new','NEW',3,0),
  folder('BN_part','PARTIAL',2,1),folder('','NEW',1,0),folder('BN_rong','NO_PDF',0,0)],
 counts:{NEW:2,EMPTY_TARGET:1,PARTIAL:1,DONE:2,NO_PDF:1,new_files:6,existing_files:4,total_files:10,...counts},...extra});
let calls=[],routes={};
ctx.fetch=async(path,opts)=>{
 calls.push({path,opts});
 if(routes[path])return routes[path](opts);
 return {ok:true,json:async()=>path==='/batch/status'?{jobs:[],coordinator:{active:0}}:{}};
};
const asked=path=>calls.filter(c=>c.path===path);
$('offlineModal').classList.add('hide');
$('rootScanDialog').classList.add('hide');
run("flush=async()=>{};token='T'");

(async()=>{
 // 1. no workspace yet: nothing is requested, the user is told what to do
 run('currentWorkspace=null');
 await $('scanWorkspaceRoot').onclick();
 assert.equal(asked('/batch/scan_root').length,0);
 assert.ok(toastWith('Chưa khởi tạo Workspace','err'));
 assert.equal(hidden('rootScanDialog'),true);

 // 2. every case is already in Data_Deidentified: dialog says so, no confirm button, info toast
 run("currentWorkspace={workspace_name:'W',data_root:'"+ROOT+"',data_deidentified:'C:/WS/Data_Deidentified'}");
 routes['/batch/scan_root']=ok(plan({NEW:0,EMPTY_TARGET:0,PARTIAL:0,DONE:3,NO_PDF:0,new_files:0,existing_files:5,total_files:5},{folders:[folder('A','DONE',3,3),folder('B','DONE',1,1),folder('C','DONE',1,1)]}));
 await $('scanWorkspaceRoot').onclick();
 assert.equal(asked('/batch/scan_root').length,1);
 assert.equal(asked('/batch/scan_root')[0].opts.method,'POST');
 assert.equal(run('workspaceMode'),'batch');
 assert.equal($('batchPaths').value,ROOT,'the export keeps using Data_Root as its scope');
 assert.equal(hidden('rootScanDialog'),false);
 assert.equal($('rootScanText').textContent,'Không có ca mới: tất cả 3 thư mục bệnh án đã có đủ trong Data_Deidentified.');
 assert.equal(hidden('rootScanConfirm'),true);
 assert.ok(!toastWith('Không có ca mới'),'the dialog already says it: no toast on top of it');
 assert.equal($('status').textContent,'Không có ca mới: tất cả 3 thư mục bệnh án đã có đủ trong Data_Deidentified.');
 assert.equal(run('working'),false,'controls are enabled again after the scan');
 assert.equal($('busy').textContent,'');
 run('closeRootScan()');
 assert.equal(hidden('rootScanDialog'),true);

 // nothing to add, but an exported file no longer matches its source: named, with what to do
 routes['/batch/scan_root']=ok(plan({NEW:0,EMPTY_TARGET:0,PARTIAL:0,DONE:1,NO_PDF:0,new_files:0,existing_files:1,total_files:1},{folders:[folder('A','DONE',1,1)],changed:['A/x.pdf']}));
 await $('scanWorkspaceRoot').onclick();
 assert.equal($('rootScanText').textContent,'Không có file mới, nhưng 1 file nguồn đã đổi so với bản trong Data_Deidentified.');
 assert.ok($('rootScanNote').textContent.includes('A/x.pdf')&&$('rootScanNote').textContent.includes('xóa file đó trong Data_Deidentified rồi quét lại'));
 run('closeRootScan()');

 // 3. Data_Root without any PDF: an error toast, no dialog; folders without PDF are counted in the message
 const before=toasts().length;
 routes['/batch/scan_root']=ok(plan({NEW:0,EMPTY_TARGET:0,PARTIAL:0,DONE:0,NO_PDF:2,new_files:0,existing_files:0,total_files:0},{folders:[folder('A','NO_PDF',0,0),folder('B','NO_PDF',0,0)]}));
 await $('scanWorkspaceRoot').onclick();
 assert.equal(hidden('rootScanDialog'),true);
 assert.ok(toasts().length>before);
 const empty=toastWith('Data_Root không có PDF nào','err');
 assert.ok(empty&&empty.textContent.includes(ROOT)&&empty.textContent.includes('2 thư mục chưa có file PDF'));

 // 4. new cases: counts, list ordered by what needs work, confirm label, explanations
 routes['/batch/scan_root']=ok(plan());
 await $('scanWorkspaceRoot').onclick();
 assert.equal(hidden('rootScanDialog'),false);
 assert.equal($('rootScanText').textContent,'Tìm thấy 6 thư mục có PDF: 2 mới, 1 có thư mục đích trống, 1 còn thiếu file, 2 đã có đủ (bỏ qua). Sẽ thêm 6 file vào hàng đợi; bỏ qua 4 file đã xuất.');
 assert.equal(hidden('rootScanConfirm'),false);
 assert.equal($('rootScanConfirm').textContent,'Thêm 6 file vào hàng đợi');
 assert.ok($('rootScanNote').textContent.includes('1 thư mục không có file PDF'));
 const rows=$('rootScanList').children.map(text);
 assert.equal(rows.length,7);
 assert.ok(rows[0].includes('BN_part')&&rows[0].includes('Thiếu file')&&rows[0].includes('1/2'));
 assert.ok(rows[1].includes('BN_empty')&&rows[1].includes('Thư mục đích trống — sẽ xử lý'));
 assert.ok(rows.some(r=>r.includes('(PDF rời trong Data_Root)')&&r.includes('Mới')));
 assert.ok(rows.at(-1).includes('BN_done')&&rows.at(-1).includes('Đã có đủ — bỏ qua'));
 assert.ok(rows.some(r=>r.includes('BN_rong')&&r.includes('Không có PDF')));
 assert.equal(run('rootScanOpen'),true);
 run('closeRootScan()');
 assert.equal(run('rootScanOpen'),false);

 // a long list is cut, the rest is counted
 const many=Array.from({length:305},(_,i)=>folder('BN_'+String(i).padStart(3,'0'),'NEW',1,0));
 routes['/batch/scan_root']=ok(plan({NEW:305,EMPTY_TARGET:0,PARTIAL:0,DONE:0,NO_PDF:0,new_files:305,existing_files:0,total_files:305},{folders:many}));
 await $('scanWorkspaceRoot').onclick();
 const long=$('rootScanList').children.map(text);
 assert.equal(long.length,301);
 assert.equal(long.at(-1),'… và 5 thư mục khác');
 run('closeRootScan()');

 // 5. some of the missing files already wait in the queue: only the others are added
 routes['/batch/scan_root']=ok(plan({},{queued:2}));
 await $('scanWorkspaceRoot').onclick();
 assert.ok($('rootScanText').textContent.includes('Sẽ thêm 4 file vào hàng đợi'));
 assert.ok($('rootScanText').textContent.includes('2 file đã nằm sẵn trong hàng đợi'));
 assert.equal($('rootScanConfirm').textContent,'Thêm 4 file vào hàng đợi');
 run('closeRootScan()');
 // ...and when all of them are queued there is nothing to add, only a hint on what to do next
 routes['/batch/scan_root']=ok(plan({},{queued:6}));
 await $('scanWorkspaceRoot').onclick();
 assert.equal(hidden('rootScanConfirm'),true);
 assert.ok($('rootScanText').textContent.includes('6 file chưa có trong Data_Deidentified đã nằm sẵn trong hàng đợi'));
 assert.ok($('rootScanNote').textContent.includes('Chạy / tiếp tục'));
 assert.ok(!toastWith('đã nằm sẵn trong hàng đợi'),'dialog text is not repeated as a toast');
 run('closeRootScan()');
 // already approved (READY) files only need exporting: the hint must not send the user back to "Chạy / tiếp tục"
 routes['/batch/scan_root']=ok(plan({},{queued:6,queued_ready:6}));
 await $('scanWorkspaceRoot').onclick();
 assert.ok($('rootScanNote').textContent.includes('Xuất các PDF đã duyệt'));
 assert.ok(!$('rootScanNote').textContent.includes('Chạy / tiếp tục'));
 run('closeRootScan()');
 routes['/batch/scan_root']=ok(plan({},{queued:6,queued_ready:2}));
 await $('scanWorkspaceRoot').onclick();
 const mixed=$('rootScanNote').textContent;
 assert.ok(mixed.includes('2 file đã duyệt xong')&&mixed.includes('Xuất các PDF đã duyệt')&&mixed.includes('Chạy / tiếp tục'));
 run('closeRootScan()');

 // 6. scan failure: error toast and status, no dialog, controls back
 routes['/batch/scan_root']=refused('Chưa khởi tạo Workspace hoặc không thấy Data_Root');
 const failedBefore=toasts().length;
 await $('scanWorkspaceRoot').onclick();
 assert.equal(hidden('rootScanDialog'),true);
 assert.ok(toasts().length>failedBefore&&toastWith('Chưa khởi tạo Workspace hoặc không thấy Data_Root','err'));
 assert.equal(run('working'),false);

 // 7. confirm: server is asked for exactly Data_Root with skip_existing, success toast, dialog closes
 routes['/batch/scan_root']=ok(plan());
 await $('scanWorkspaceRoot').onclick();
 routes['/batch/enqueue']=ok({ids:['1','2','3','4','5','6'],cloned_folders:[],scan:{queued:0,counts:{existing_files:4,new_files:6}}});
 await $('rootScanConfirm').onclick();
 const sent=asked('/batch/enqueue');
 assert.equal(sent.length,1);
 assert.deepEqual(JSON.parse(sent[0].opts.body),{paths:[ROOT],skip_existing:true});
 assert.ok(toastWith('Đã thêm 6 file mới vào hàng đợi (bỏ qua 4 file đã có). Bấm "Chạy / tiếp tục" để xử lý.','success'));
 assert.equal(hidden('rootScanDialog'),true);
 assert.equal(run('working'),false);

 // the queue already held 2 of them: the toast counts only what is new
 await $('scanWorkspaceRoot').onclick();
 routes['/batch/enqueue']=ok({ids:['1','2','3','4','5','6'],cloned_folders:[],scan:{queued:2,counts:{existing_files:4,new_files:6}}});
 await $('rootScanConfirm').onclick();
 assert.ok(toastWith('Đã thêm 4 file mới vào hàng đợi (bỏ qua 4 file đã có; 2 file đã nằm sẵn trong hàng đợi).','success'));

 // Data_Deidentified changed while the dialog was open: nothing new any more
 await $('scanWorkspaceRoot').onclick();
 routes['/batch/enqueue']=ok({ids:[],cloned_folders:[],scan:{queued:0,counts:{existing_files:10,new_files:0}}});
 await $('rootScanConfirm').onclick();
 assert.ok(toastWith('Không còn file mới: Data_Deidentified đã thay đổi trong lúc xem','info'));
 assert.equal(hidden('rootScanDialog'),true);

 // refusal: the dialog stays open with the reason, the error toast shows over it
 await $('scanWorkspaceRoot').onclick();
 routes['/batch/enqueue']=refused('Chưa khởi tạo Workspace hoặc không thấy Data_Root');
 await $('rootScanConfirm').onclick();
 assert.equal(hidden('rootScanDialog'),false);
 assert.ok($('rootScanNote').textContent.includes('Không thêm được file vào hàng đợi'));
 assert.equal(run('working'),false);
 assert.equal(hidden('rootScanConfirm'),false,'the user can try again');

 // 8. Escape closes, Ctrl+S is locked while the dialog is open, Cancel button closes too
 let prevented=0;
 ctx.key={code:'Escape',preventDefault(){prevented++}};
 run('handleShortcutKeydown(key)');
 assert.equal(hidden('rootScanDialog'),true);assert.equal(prevented,1);
 await $('scanWorkspaceRoot').onclick();
 ctx.key={code:'KeyS',ctrlKey:true,preventDefault(){prevented++}};
 run("saved=0;triggerShortcutButton=()=>{saved++};handleShortcutKeydown(key)");
 assert.equal(run('saved'),0);assert.equal(prevented,2);
 assert.equal(hidden('rootScanDialog'),false);
 $('rootScanCancel').onclick();
 assert.equal(hidden('rootScanDialog'),true);

 // 9. batch export: files that are already in Data_Deidentified are skipped, said so and listed
 run("workspaceMode='batch';queueId=null;data=null;$('folderDestination').value='C:/WS/Data_Deidentified'");
 const already=[{id:'a1',source_name:'a1.pdf',rel:'BN_01/a1.pdf',target:'C:/WS/Data_Deidentified/BN_01/a1.pdf',stale:false},{id:'a2',source_name:'a2.pdf',rel:'BN_02/a2.pdf',target:'C:/WS/Data_Deidentified/BN_02/a2.pdf',stale:true}];
 routes['/batch/release_folder']=ok({directory:'C:/WS/Data_Deidentified/BN',exported:[{id:'n1',output:'C:/WS/Data_Deidentified/BN/n1.pdf'}],pending:[],comparisons:[],already});
 let busySeen='';
 const baseRelease=routes['/batch/release_folder'];
 routes['/batch/release_folder']=async o=>{busySeen=$('busy').textContent;return baseRelease(o)};
 await run('exportFolder()');
 assert.equal(busySeen,'⏳ Đang quét Data_Deidentified và xuất file chưa có…');
 assert.equal($('busy').textContent,'');
 assert.ok(!toastWith('Bỏ qua 2 file đã có trong Data_Deidentified'),'the skip count is part of the result message, not a second toast');
 assert.ok(toastWith('1 file đã sửa sau lần xuất, bản ở đích vẫn là bản cũ. Muốn thay, làm theo thứ tự: mở file đó → "Xuất PDF thử" → duyệt lại → xóa bản cũ trong Data_Deidentified → "Xuất các PDF đã duyệt".','err'));
 assert.ok(toastWith('Đã xuất 1 PDF.')&&toastWith('Bỏ qua 2 file đã có (không tạo bản _Copy).'));
 const shown=text($('folderResult'));
 assert.ok(shown.includes('BN_01/a1.pdf — Đã có trong Data_Deidentified — bỏ qua'),'the patient folder is part of the name: file names repeat in every folder');
 assert.ok(shown.includes('BN_02/a2.pdf — Đã có ở đích nhưng đã sửa sau lần xuất'));

 // an "already" file whose queue row never finished is not called "edited": other wording, information only
 routes['/batch/release_folder']=ok({directory:null,exported:[],pending:[],comparisons:[],already:[{id:'q1',source_name:'q1.pdf',target:'T',stale:true,state:'QUEUED'},{id:'e1',source_name:'e1.pdf',target:'T',stale:true,state:'NEEDS_REVIEW'}]});
 await run('exportFolder()');
 assert.ok(text($('folderResult')).includes('q1.pdf — Đã có ở đích; bản trong hàng đợi chưa xử lý xong'));
 assert.ok(text($('folderResult')).includes('e1.pdf — Đã có ở đích nhưng đã sửa sau lần xuất'));
 assert.ok(toastWith('1 file đã sửa sau lần xuất','err'));
 assert.ok(toastWith('1 file đã có ở đích nên không xuất lại; bản tương ứng trong hàng đợi chưa xử lý xong','info'));

 // nothing new at all: said plainly, as information (not an error)
 routes['/batch/release_folder']=ok({directory:null,exported:[],pending:[],comparisons:[],already:[already[0]]});
 const nothingBefore=toasts().length;
 await run('exportFolder()');
 const nothing=toasts().slice(nothingBefore).find(t=>t.textContent.includes('Không có file mới cần xuất: tất cả đã có trong Data_Deidentified.'));
 assert.ok(nothing&&nothing.classList.contains('info'));
 assert.equal(toasts().length-nothingBefore,1,'one toast says it, not three');
 assert.equal($('status').classList.contains('err'),false);
 assert.ok(text($('folderResult')).includes('Không có file mới cần xuất'));

 // pending files and already-exported files side by side: pending ones still feed the issue list, only they do
 routes['/batch/release_folder']=ok({directory:null,exported:[],pending:[{id:'p1',source_name:'p1.pdf',reason:'Chưa duyệt',issues:[]}],comparisons:[],already});
 await run('exportFolder()');
 assert.deepEqual([...run('[...fileIssues.keys()]')],['p1.pdf']);
 assert.ok(text($('folderResult')).includes('p1.pdf — Chưa duyệt'));

 // the source of an exported file was replaced on disk: named as such, with the steps in order
 routes['/batch/release_folder']=ok({directory:null,exported:[],pending:[],comparisons:[],already:[{id:'s1',source_name:'s1.pdf',rel:'BN_03/s1.pdf',target:'T',stale:true,state:'READY',source_changed:true}]});
 const changedBefore=toasts().length;
 await run('exportFolder()');
 assert.ok(text($('folderResult')).includes('BN_03/s1.pdf — Bản ở đích là bản cũ: file nguồn đã đổi'));
 const changedToasts=toasts().slice(changedBefore).map(t=>t.textContent);
 assert.ok(changedToasts.some(t=>t.includes('1 file nguồn đã đổi')&&t.includes('"Thêm vào hàng đợi"')&&t.includes('xóa bản cũ trong Data_Deidentified')));
 assert.ok(!changedToasts.some(t=>t.includes('đã sửa sau lần xuất')||t.includes('chưa xử lý xong')));
 assert.ok($('status').textContent.startsWith('Không xuất thêm file nào'),'it must not read as "everything is there"');

 // connecting another workspace moves the export scope with it; a state refresh keeps what was typed
 const ws=n=>"applyWorkspace({workspace_name:'"+n+"',data_root:'C:/"+n+"/Data_Root',data_deidentified:'C:/"+n+"/Data_Deidentified'})";
 run(ws('A'));
 assert.equal($('batchPaths').value,'C:/A/Data_Root');
 run("$('batchPaths').value='C:/A/Data_Root\\nE:/extra'");
 run(ws('A'));
 assert.equal($('batchPaths').value,'C:/A/Data_Root\nE:/extra');
 run(ws('B'));
 assert.equal($('batchPaths').value,'C:/B/Data_Root');
 assert.equal($('folderDestination').value,'C:/B/Data_Deidentified');

 // adding files shows the whole queue again: after an export the filter sits on "Đã bàn giao" and would hide them
 routes['/batch/enqueue']=ok({ids:['a'],cloned_folders:[]});
 $('batchFilter').value='READY';
 await run("batchAction('/batch/pause')");
 assert.equal($('batchFilter').value,'READY');
 await run("batchAction('/batch/enqueue',{paths:['x']})");
 assert.equal($('batchFilter').value,'');

 // a file that cannot be exported is named with its patient folder: "ho_so.pdf" exists in every one of them
 routes['/batch/release_folder']=ok({directory:null,exported:[],comparisons:[],already:[],pending:[
  {id:'p1',source_name:'ho_so.pdf',rel:'BN_01/ho_so.pdf',reason:'Chưa duyệt',issues:[]},{id:'p2',source_name:'ho_so.pdf',rel:'BN_02/ho_so.pdf',reason:'Đã hủy xử lý',issues:[]}]});
 await run('exportFolder()');
 assert.ok(text($('folderResult')).includes('BN_01/ho_so.pdf — Chưa duyệt')&&text($('folderResult')).includes('BN_02/ho_so.pdf — Đã hủy xử lý'));
 assert.deepEqual([...run('[...fileIssues.keys()]')],['BN_01/ho_so.pdf','BN_02/ho_so.pdf']);

 // a lost and regained connection must not move the user off the queue tab
 routes['/state']=ok({token:'T2',review:null,queue_id:null,files:[]});
 run("workspaceMode='batch';serverOffline=true;data=null;queueId=null");
 await run('refreshBatch()');
 assert.equal(run('serverOffline'),false);
 assert.equal(run('token'),'T2');
 assert.equal(run('workspaceMode'),'batch');

 // an old server without "already" keeps working
 routes['/batch/release_folder']=ok({directory:'D',exported:[{id:'n1',output:'D/n1.pdf'}],pending:[],comparisons:[]});
 await run('exportFolder()');
 assert.ok(toastWith('Đã xuất 1 PDF.'));

 // export refused by the server: error toast, busy text cleared, controls back
 routes['/batch/release_folder']=refused('Nhập đường dẫn PDF/thư mục cần xuất');
 await run('exportFolder()');
 assert.ok(toastWith('Nhập đường dẫn PDF/thư mục cần xuất','err'));
 assert.equal($('busy').textContent,'');
 assert.equal(run('working'),false);
 // 10. plain "Thêm vào hàng đợi": the answer says how many files were added and which were skipped, and why
 run("workspaceMode='batch'");
 $('batchPaths').value=ROOT;
 routes['/batch/enqueue']=ok({ids:['a','b'],added:1,already_queued:1,already_exported:3,cloned_folders:[]});
 await $('batchAdd').onclick();
 const addedMessage='Đã thêm 1 file mới vào hàng đợi (bỏ qua 1 file đã nằm trong hàng đợi, 3 file đã có trong Data_Deidentified). Bấm "Chạy / tiếp tục" để xử lý.';
 assert.ok(toastWith(addedMessage,'success'));
 assert.equal($('status').textContent,addedMessage);
 routes['/batch/enqueue']=ok({ids:['a'],added:0,already_queued:0,already_exported:2,cloned_folders:[]});
 await $('batchAdd').onclick();
 assert.ok(toastWith('Không có file mới để thêm (bỏ qua 2 file đã có trong Data_Deidentified).','info'));
 assert.equal($('status').textContent,'Không có file mới để thêm (bỏ qua 2 file đã có trong Data_Deidentified).');
 // an old server sends no counts: every returned id counts as added
 routes['/batch/enqueue']=ok({ids:['a','b'],cloned_folders:[]});
 await $('batchAdd').onclick();
 assert.ok(toastWith('Đã thêm 2 file mới vào hàng đợi. Bấm "Chạy / tiếp tục" để xử lý.','success'));
 // refused: only the error toast, no "added" message
 routes['/batch/enqueue']=refused('Nhập danh sách đường dẫn PDF hoặc thư mục');
 const refusedBefore=toasts().length;
 assert.equal(await $('batchAdd').onclick(),null);
 assert.ok(toastWith('Nhập danh sách đường dẫn PDF hoặc thư mục','err'));
 assert.ok(!toasts().slice(refusedBefore).some(t=>t.textContent.includes('file mới')));
 console.log('OK test_ui_root_scan');
})().catch(e=>{console.error(e);process.exitCode=1});
