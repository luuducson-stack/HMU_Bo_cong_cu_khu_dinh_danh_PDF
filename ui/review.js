let workspaceMode='local';
const folderDestinations={local:'',batch:''};
let exportStatusText='';
let queueId=null,batchRows=[],batchIssues=[],previewOutput=false;
const batchSelected=new Set(),retryingIds=new Set(),autoOpenedRetries=new Set();
const batchLabels={QUEUED:'Chờ xử lý',PREPARING:'Đang phân tích',EXPORTING:'Đang khử / xuất',VERIFYING:'Đang kiểm PDF',NEEDS_REVIEW:'Chờ duyệt',READY:'Đã bàn giao',FAILED:'Lỗi',CANCELLING:'Đang dừng tiến trình',CANCELLED:'Đã hủy',DUPLICATE:'Trùng nội dung',DELETING:'Xóa chưa xong — thử Xóa lại'};
let token='',data=null,pn=0,img=new Image(),manual=false,start=null,preview=null,files=[],dirty=false,editVersion=0,working=false,focusedItemKey=null;
let wsIssues=null,wsShownDigest=null,wsApproving=false,wsLoadSeq=0;
let saveQueue=Promise.resolve();
function identity(){return {job_id:data.job_id,revision:data.revision}}
function acceptState(r,preservePage){
 focusedItemKey=null;
 data=r.review;
 queueId=r.queue_id||null;
 batchIssues=[];
 previewOutput=false;
 if(r.files)files=r.files;
 setMode(queueId?'batch':'local');
 if(r.session){
  if($('localPath')&&r.session.selected_path)$('localPath').value=r.session.selected_path;
  // Phiên chỉ lưu một thư mục đích; file hàng đợi không được ghi đè thư mục đã có của chế độ Hàng đợi (vd. Data_Deidentified).
  if($('folderDestination')&&r.session.destination&&(!queueId||!$('folderDestination').value))$('folderDestination').value=r.session.destination;
  if($('sid')&&r.session.study_id)$('sid').value=r.session.study_id;
  if($('wholeCase')&&r.session.whole_case!==undefined)$('wholeCase').checked=!!r.session.whole_case;
 }
 if(typeof preservePage==='number'){
  pn=Math.max(0,Math.min((data?.pages?.length||1)-1,preservePage));
 }else if(!queueId&&r.session&&typeof r.session.active_page==='number'&&r.session.active_page>=1){
  pn=Math.max(0,Math.min((data?.pages?.length||1)-1,r.session.active_page-1));
 }else if(preservePage===true&&data&&data.pages){
  pn=Math.max(0,Math.min(data.pages.length-1,pn));
 }else{
  pn=0;
 }
 dirty=false;
 clearTimeout(timer);
 $('download').classList.add('hide');
 $('auditModal').classList.add('hide');
 $('auditModal').textContent='';
 show();
 if(queueId)loadBatchQc();
}
function setWorking(on){working=on;document.querySelectorAll('button,input,select,textarea').forEach(e=>e.disabled=on);renderBatch();updateWorkspace();updateSelectAllControl();syncWorkspaceApproval()}
function setMode(mode){
 const changed=workspaceMode!==mode;
 if(changed){
  const destination=$('folderDestination');
  folderDestinations[workspaceMode]=destination.value;
  destination.value=folderDestinations[mode];
  // The export result of one tab is meaningless on the other (the result list below is cleared too).
  if(exportStatusText&&$('status').textContent===exportStatusText)status('');
  exportStatusText='';
  $('folderResult').replaceChildren();
  $('auditModal').classList.add('hide');
 }
 workspaceMode=mode;
 updateWorkspace();
 // Only on a real change: every queue file open calls setMode('batch'), and a load rescans the workspace.
 if(changed&&mode==='batch'&&currentWorkspace)loadWorkspaceIssues();
 if(!data)status(mode==='batch'?'Nhập đường dẫn để thêm PDF vào hàng đợi':'Chọn PDF hoặc nhập đường dẫn của một ca');
}
function queueReviewRows(){return batchRows.filter(r=>r.id===queueId||!r.state||['NEEDS_REVIEW','READY'].includes(r.state))}
function updateFileNav(){
 const list=queueId?queueReviewRows():files;
 const idx=!data?-1:queueId?list.findIndex(r=>r.id===queueId):list.findIndex(f=>f.job_id===data.job_id);
 const multi=!!data&&list.length>1&&idx>=0;
 $('prevFile').classList.toggle('hide',!multi);
 $('nextFile').classList.toggle('hide',!multi);
 $('filePos').classList.toggle('hide',!multi);
 $('prevFile').disabled=working||!multi||idx<=0;
 $('nextFile').disabled=working||!multi||idx>=list.length-1;
 $('filePos').textContent=multi?'File '+(idx+1)+'/'+list.length:'';
}
function updateWorkspace(){
 const batch=workspaceMode==='batch';
 const reviewing=!!data && batch===!!queueId;
 $('localMode').setAttribute('aria-pressed',String(!batch));
 $('batchMode').setAttribute('aria-pressed',String(batch));
 $('batchPanel').classList.toggle('hide',!batch);
 $('upload').classList.toggle('hide',batch||$('uploadInputs').classList.contains('hide'));
 $('workflow').classList.toggle('hide',!reviewing);
 $('batchReview').classList.toggle('hide',!reviewing||!batch);
 $('folderPanel').classList.toggle('hide',!batch&&!reviewing);
 $('exportFolder').disabled=working||(!batch&&!reviewing);
 $('folderScope').textContent=batch
  ? 'Phạm vi theo đường dẫn hàng đợi ở trên. Chỉ xuất PDF đủ điều kiện QC.'
  : 'Xuất từ công việc đang mở ('+(files.length||1)+' PDF), giữ tên file gốc.';
 if(typeof syncCaseApproval==='function')syncCaseApproval();
 updateFileNav();
 if(typeof syncShortcutHints==='function')syncShortcutHints();
}
window.addEventListener('beforeunload',e=>{if(dirty||working){e.preventDefault();e.returnValue=''}});
const $=id=>document.getElementById(id),canvas=$('canvas'),ctx=canvas.getContext('2d');
let currentWorkspace=null;
function applyWorkspace(ws){
 if(!ws)return;
 // The queue paths are the export scope: left on the previous Data_Root they would export that workspace into this one.
 if(ws.data_root&&ws.data_root!==(currentWorkspace&&currentWorkspace.data_root)&&$('batchPaths'))$('batchPaths').value=ws.data_root;
 currentWorkspace=ws;
 if($('workspaceName')&&ws.workspace_name)$('workspaceName').value=ws.workspace_name;
 if($('workspaceDataRoot'))$('workspaceDataRoot').textContent=ws.data_root||'Chưa kết nối';
 if($('workspaceDataDeidentified'))$('workspaceDataDeidentified').textContent=ws.data_deidentified||'Chưa kết nối';
 if(ws.data_deidentified){
  if($('folderDestination'))$('folderDestination').value=ws.data_deidentified;
  folderDestinations.local=ws.data_deidentified;
  folderDestinations.batch=ws.data_deidentified;
 }
}
$('initWorkspace').onclick=async()=>{
 const name=($('workspaceName').value||'').trim();
 if(!name){status('Nhập tên Workspace ngoài Desktop',true);notify('Vui lòng nhập tên Workspace ngoài Desktop','err');return}
 try{
  setWorking(true);
  const r=await request('/workspace/init',JSON.stringify({workspace_name:name}));
  applyWorkspace(r);
  if(workspaceMode==='batch')loadWorkspaceIssues();
  const msg='Đã kết nối Workspace: '+r.workspace_name;
  status(msg);
  notify(msg,'success');
 }catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e),'err')}finally{setWorking(false)}
};
$('scanWorkspaceRoot').onclick=async()=>{
 if(!currentWorkspace||!currentWorkspace.data_root){
  status('Chưa khởi tạo Workspace. Vui lòng bấm Tạo / Kết nối Workspace trước.',true);
  notify('Chưa khởi tạo Workspace. Vui lòng bấm Tạo / Kết nối Workspace trước.','err');
  return;
 }
 if(working)return;
 setMode('batch');
 $('batchPaths').value=currentWorkspace.data_root;
 let r=null;
 try{
  setWorking(true);
  $('busy').textContent='⏳ Đang quét Data_Root và đối chiếu Data_Deidentified…';
  r=await request('/batch/scan_root','{}',{'Content-Type':'application/json'});
  if(!r||!r.counts||!Array.isArray(r.folders)){r=null;throw Error('Phản hồi quét Data_Root không hợp lệ; thử quét lại')}
 }catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e),'err')}
 finally{$('busy').textContent='';setWorking(false)}
 if(r)openRootScan(r);
};
$('rootScanCancel').onclick=()=>closeRootScan();
$('rootScanConfirm').onclick=()=>confirmRootScan();
$('localMode').onclick=()=>setMode('local');
$('wsRefresh').onclick=()=>loadWorkspaceIssues();
// Refresh first: consent must cover the list as it is now, not as it was when last drawn.
$('wsApprove').onclick=async()=>{await loadWorkspaceIssues();openWorkspaceApproval()};
$('wsApproveCancel').onclick=()=>closeWorkspaceApproval();
$('wsApproveConfirm').onclick=()=>confirmWorkspaceApproval();
$('wsConsent').onchange=()=>updateApproveButton();
$('wsReviewer').oninput=()=>updateApproveButton();
$('batchMode').onclick=()=>setMode('batch');
async function request(path,body,headers={}){
 try{
  const r=await fetch(path,{method:'POST',headers:{'X-HMU-Token':token,...headers},body});
  const d=await r.json();
  if(!r.ok){const err=Error(d.error||'Không thực hiện được');err.detail=d.error_detail;err.status=r.status;throw err}
  return d;
 }catch(e){
  if(e instanceof TypeError||e.message==='Failed to fetch'||(e.message&&e.message.includes('fetch'))){
   showOfflineModal();
  }
  throw e;
 }
}
function status(t,isErr=false){$('status').textContent=t;$('status').classList.toggle('err',!!isErr)}
function notify(msg,type='info',duration=10000){
 const box=$('toastContainer');
 if(!box||!document.createElement)return;
 const t=document.createElement('div');
 t.className='pill-toast '+type;
 t.classList?.add('pill-toast');
 t.classList?.add(type);
 t.textContent=msg;
 t.title=msg;
 const close=()=>{t.classList?.add('out');setTimeout(()=>t.remove?.(),280)};
 t.onclick=close;
 box.append(t);
 setTimeout(close,duration);
}
// Error text for the reviewer. The PDF library prints Windows paths with every backslash doubled and names the private working
// copy (…\source_private.pdf); class names (FileDataError:) are for developers, so a code error alone keeps them.
function cleanErrorText(text,name,category){
 let out=String(text||'');
 if(/[A-Za-z]:\\\\/.test(out))out=out.replace(/\\\\/g,'\\');
 out=out.replace(/'?[A-Za-z]:[\\/][^'"\n]*?source_private\.(?:pdf|pending)'?/gi,name?'«'+name+'»':'file nguồn');
 if(category!=='CODE_ERROR')out=out.replace(/\b[A-Z][A-Za-z]*(?:Error|Exception)[A-Za-z]*: /g,'');
 return out;
}
function formatErrorToast(errOrDetail,fallbackFile){
 if(!errOrDetail)return 'Đã xảy ra lỗi không xác định';
 const detail=(errOrDetail&&typeof errOrDetail==='object'&&errOrDetail.category)?errOrDetail:(errOrDetail?.detail||null);
 let msg=(detail&&detail.message)||errOrDetail.message||String(errOrDetail);
 if(typeof msg==='string'){
  if(msg.startsWith('Error: '))msg=msg.slice(7);
  if(msg.startsWith('Lỗi: '))msg=msg.slice(5).trim();
  if(msg.startsWith('[Lỗi File:')||msg.startsWith('[Lỗi Code:')||msg.startsWith('[Lỗi Xung đột]'))return cleanErrorText(msg,fallbackFile,detail&&detail.category);
 }
 // The engine reports its working copy ("source_private.pdf"): show the real name of the open file instead, or none.
 const internalName=n=>/^source_private\.(pdf|pending)$/i.test(n||'');
 const openName=data&&(files.find(f=>f.job_id===data.job_id)||{}).name;
 let src=detail&&detail.source_file;
 if(internalName(src))src=openName||null;
 src=src||fallbackFile||null;
 const loc=detail&&detail.code_location;
 let out=msg;
 // A ValueError is a rule refusal written for the user: no code location in front of it.
 if(detail&&detail.category==='CODE_ERROR'&&loc&&loc.file&&detail.error_type!=='ValueError'){
  out='[Lỗi Code: '+loc.file+':'+loc.line+'] '+msg;
  if(src&&!out.includes(src))out+=' · File: '+src;
 }else if(src){
  out='[Lỗi File: '+src+'] '+msg;
 }else if(detail&&detail.category==='CONFLICT_ERROR'){
  out='[Lỗi Xung đột] '+msg;
 }
 // "Message <- deeper cause": the message is already shown, so only what lies below it is added.
 const cause=detail&&detail.root_cause?(detail.root_cause.startsWith(msg+' <- ')?detail.root_cause.slice(msg.length+4):detail.root_cause):'';
 const repeatsMessage=!!(cause&&cause.endsWith(msg));
 if(cause&&!repeatsMessage&&!out.includes(cause)){
  out+=' · Gốc lỗi: '+cause;
 }else if(!repeatsMessage&&detail&&detail.error_type&&detail.error_type!=='Error'&&!out.includes(detail.error_type)){
  out+=' ('+detail.error_type+')';
 }
 return cleanErrorText(out,src,detail&&detail.category);
}
// Files that could not be exported / reviewed, listed under the toolbar: which file, which page, what exactly.
const fileIssues=new Map();
function activeFileName(){const cur=data&&files.find(f=>f.job_id===data.job_id);return (cur&&cur.name)||(data&&data.source_file)||null}
function caseFileLabel(f){return (fileIssues.has(f.name)?'⚠ ':'')+f.name+' ('+f.reviewed+'/'+f.pages+')'}
function renderFileIssues(){
 const box=$('fileIssues');if(!box)return;
 box.replaceChildren();box.classList.toggle('hide',!fileIssues.size);
 const picker=$('caseFile');
 if(picker&&picker.children)[...picker.children].forEach(o=>{const f=files.find(x=>String(x.index)===String(o.value));if(f)o.textContent=caseFileLabel(f)});
 if(!fileIssues.size)return;
 const head=document.createElement('p');head.className='issues-head';
 head.textContent='⚠ '+fileIssues.size+' file lỗi / chưa xuất được — sửa đúng chỗ rồi xuất lại';box.append(head);
 const active=activeFileName();
 for(const i of fileIssues.values()){
  const row=document.createElement('div');row.className='item';
  const text=document.createElement('span');
  text.textContent='⚠ '+i.file+' — '+(i.page&&!/^Trang \d/.test(i.message)&&!i.multiPage?'Trang '+i.page+': ':'')+i.message;
  row.append(text);
  if(active===i.file&&i.page)row.append(batchButton('Đến trang '+i.page,()=>navigate(i.page-1)));
  else if(i.action)row.append(batchButton('Mở / duyệt',i.action));
  box.append(row);
 }
}
function addFileIssue(issue){if(!issue||!issue.file)return;fileIssues.set(issue.file,issue);renderFileIssues()}
function clearFileIssue(file){if(fileIssues.delete(file))renderFileIssues()}
function clearFileIssues(){fileIssues.clear();renderFileIssues()}
function caseOpenAction(index){return index&&files.some(f=>f.index===index)?()=>openCaseFile(index):null}
// Only errors that say which file/page failed go to the list (error_detail.where), never generic ones such as "busy".
function reportFileError(err,fallbackFile){
 const d=(err&&err.detail)||{},w=d.where||{};
 const file=w.file||d.source_file||(w.page||w.pages?fallbackFile:null);
 if(!file)return;
 const index=w.index||(files.find(f=>f.name===file)||{}).index;
 addFileIssue({file,page:w.page||(w.pages&&w.pages[0])||null,multiPage:!!(w.pages&&w.pages.length),message:d.message||(err&&err.message)||String(err),action:caseOpenAction(index)});
}
const ISSUE_LABELS={PATIENT_NAME:'Họ tên bệnh nhân',PATIENT_NAME_REVIEW:'Họ tên bệnh nhân',RELATIVE_NAME:'Tên người thân',
 HEALTHCARE_STAFF_NAME:'Tên nhân viên y tế',PERSON_NAME:'Họ tên',PERSON_NAME_UNCLASSIFIED:'Họ tên (chưa phân loại)',
 DATE_OF_BIRTH:'Ngày sinh',YEAR_OF_BIRTH:'Năm sinh',ADDRESS_VN:'Địa chỉ',PHONE_NUMBER_VN:'Số điện thoại',CONTACT_PHONE:'Số điện thoại liên hệ',
 NATIONAL_ID:'CCCD/CMND',HEALTH_INSURANCE_ID:'Mã BHYT',EMAIL:'Email',ACCESS_CREDENTIAL:'Mã truy cập/tài khoản',
 SIGNATURE_REGION:'Vùng chữ ký',OCR_UNREADABLE:'OCR chưa đọc được'};
// "Họ tên bệnh nhân (tr. 1, 3); Địa chỉ (tr. 2)": which field of which page raised a QC warning. Kind and page only, never the PHI text.
function formatIssueSummary(issues,unreadablePages){
 const groups=new Map();
 const add=(kind,page)=>{if(!groups.has(kind))groups.set(kind,new Set());groups.get(kind).add(page)};
 (issues||[]).forEach(i=>add(i.kind,i.page));
 (unreadablePages||[]).forEach(pn=>add('OCR_UNREADABLE',pn));
 return [...groups].map(([kind,pages])=>(ISSUE_LABELS[kind]||kind)+' (tr. '+[...pages].sort((a,b)=>a-b).join(', ')+')').join('; ');
}
function issueSuffix(issues,unreadablePages){const text=formatIssueSummary(issues,unreadablePages);return text?' · Trường cảnh báo: '+text:''}
function formatBatchRowError(r){
 const d=r.error_detail;
 let msg=r.error||(d&&d.message)||'';
 if(!msg&&!d)return '';
 if(d&&d.root_cause&&!msg.includes(d.root_cause)){
  msg=(msg?msg+' · ':'')+'Gốc lỗi: '+d.root_cause;
 }
 if(d&&d.error_type&&d.error_type!=='Error'&&!msg.includes(d.error_type)){
  msg+=' ['+d.error_type+']';
 }
 // The place in the code is for a bug report: a problem of the file itself (corrupt, locked…) is not one.
 if(d&&d.category==='CODE_ERROR'&&d.code_location&&d.code_location.file&&!msg.includes(d.code_location.file)){
  msg+=' @ '+d.code_location.file+':'+d.code_location.line;
 }
 return cleanErrorText(msg,r.source_name,d&&d.category);
}
// The patient folder a queue row belongs to: its path under Data_Root, or just the parent folder for any other place.
// A PDF straight in Data_Root has none. Every patient folder holds files with the same names (to_1.pdf), so the name alone says nothing.
function batchFolder(r){
 const slashes=s=>String(s||'').replace(/\\/g,'/').replace(/\/+$/,'');
 const path=slashes(r.source_path),dir=path.slice(0,Math.max(0,path.lastIndexOf('/')));
 if(!dir)return '';
 const root=slashes(currentWorkspace&&currentWorkspace.data_root),low=dir.toLowerCase(),lowRoot=root.toLowerCase();
 if(root&&low===lowRoot)return '';
 if(root&&low.startsWith(lowRoot+'/'))return dir.slice(root.length+1);
 return dir.split('/').pop();
}
function batchRowName(r){const folder=batchFolder(r);return r.source_name+(folder?' ('+folder+')':'')}
const seenFailedJobs=new Map();
let serverOffline=false;
function getStorage(){
 try{
  if(typeof window!=='undefined'&&window.localStorage)return window.localStorage;
  if(typeof localStorage!=='undefined')return localStorage;
 }catch(_){}
 return null;
}
function showOfflineModal(reason){
 serverOffline=true;
 const modal=$('offlineModal');
 if(modal){
  modal.classList.remove('hide');
  if(reason&&$('offlineMessage'))$('offlineMessage').textContent=reason;
 }
}
function dismissOfflinePrompt(){
 const modal=$('offlineModal');
 if(modal)modal.classList.add('hide');
}
function getCurrentPagePatch(){
 if(!data||!data.pages||!data.pages[pn])return null;
 const p=page();
 return {
  page:p.page,
  reviewed:!!p.reviewed,
  manual_rects:structuredClone(p.manual_rects||[]),
  note:p.note||'',
  selections:(p.proposals||[]).map(q=>({id:q.id,selected:q.selected}))
 };
}
function saveOfflineSnapshot(){
 try{
  const patch=getCurrentPagePatch();
  const curFile=files.find(f=>f.job_id===data?.job_id);
  const snapshot={
   saved_at:new Date().toISOString(),
   selected_path:$('localPath')?.value?.trim()||'',
   destination:$('folderDestination')?.value?.trim()||'',
   study_id:$('sid')?.value?.trim()||'',
   whole_case:$('wholeCase')?.checked||false,
   job_id:data?data.job_id:null,
   file_index:curFile?curFile.index:(files[0]?.index||1),
   active_page:(pn||0)+1,
   page_patch:patch
  };
  const store=getStorage();
  if(store){
   store.setItem('hmu_session_backup_v1',JSON.stringify(snapshot));
  }
  const msg='Đã lưu bản sao phiên làm việc vào trình duyệt';
  if($('offlineMessage'))$('offlineMessage').textContent=msg+'. Bạn có thể bật lại Terminal bất cứ lúc nào; giao diện sẽ tự động đồng bộ.';
  notify(msg,'success');
 }catch(err){
  notify('Không thể lưu phiên tạm: '+err.message,'err');
 }
}
async function syncOfflineSnapshotIfNeeded(serverState){
 const store=getStorage();
 if(!store)return;
 const raw=store.getItem('hmu_session_backup_v1');
 if(!raw)return;
 try{
  const backup=JSON.parse(raw);
  if(backup.job_id){
   if(serverState&&serverState.review&&serverState.review.job_id!==backup.job_id&&backup.file_index){
    try{
     const sel=await request('/select_file',JSON.stringify({job_id:serverState.review.job_id,revision:serverState.review.revision,file_index:backup.file_index}));
     if(sel&&sel.review){
      serverState.review=sel.review;
      if(sel.files)serverState.files=sel.files;
     }
    }catch(_){}
   }
   if(backup.page_patch){
    const rev=(serverState&&serverState.review&&serverState.review.job_id===backup.job_id)?serverState.review.revision:0;
    const saveRes=await request('/save_page',JSON.stringify({
     job_id:backup.job_id,
     revision:rev,
     ...backup.page_patch
    }));
    if(saveRes&&saveRes.revision&&serverState&&serverState.review){
     serverState.review.revision=saveRes.revision;
    }
    if(serverState&&serverState.review&&serverState.review.pages){
     const pIdx=serverState.review.pages.findIndex(p=>p.page===backup.page_patch.page);
     if(pIdx>=0){
      const pg=serverState.review.pages[pIdx];
      pg.reviewed=backup.page_patch.reviewed;
      pg.manual_rects=structuredClone(backup.page_patch.manual_rects||[]);
      pg.note=backup.page_patch.note||'';
      if(backup.page_patch.selections){
       backup.page_patch.selections.forEach(sel=>{
        const prop=(pg.proposals||[]).find(q=>q.id===sel.id);
        if(prop)prop.selected=sel.selected;
       });
      }
     }
    }
   }
   try{
    await request('/session/save',JSON.stringify({
     selected_path:backup.selected_path,
     destination:backup.destination,
     study_id:backup.study_id,
     whole_case:backup.whole_case,
     active_file_index:backup.file_index,
     active_page:backup.active_page
    }));
   }catch(_){}
   if(serverState){
    if(!serverState.session)serverState.session={};
    serverState.session.active_page=backup.active_page;
    if(backup.selected_path)serverState.session.selected_path=backup.selected_path;
    if(backup.destination)serverState.session.destination=backup.destination;
    if(backup.study_id)serverState.session.study_id=backup.study_id;
    if(backup.whole_case!==undefined)serverState.session.whole_case=backup.whole_case;
   }
  }
  store.removeItem('hmu_session_backup_v1');
  notify('Đã tự động khôi phục và đồng bộ phiên làm việc trước đó','success');
 }catch(err){
  console.warn('Lỗi đồng bộ snapshot:',err);
 }
}
function pushSessionMeta(){
 if(workspaceMode!=='local'||queueId)return Promise.resolve();
 const selected=$('localPath')?.value?.trim()||'';
 if(!selected)return Promise.resolve();
 const curFile=files.find(f=>f.job_id===data?.job_id);
 const payload={
  selected_path:selected,
  destination:$('folderDestination')?.value?.trim()||'',
  study_id:$('sid')?.value?.trim()||'',
  whole_case:$('wholeCase')?.checked||false,
  active_file_index:curFile?curFile.index:(files[0]?.index||1),
  active_page:(pn||0)+1
 };
 return request('/session/save',JSON.stringify(payload)).catch(()=>{});
}
function addInputListener(el,fn){
 if(!el)return;
 if(typeof el.addEventListener==='function')el.addEventListener('change',fn);
 else el.onchange=fn;
}
async function requestAsync(path,body,headers={},fallback='Đang xử lý bất đồng bộ…'){
 status('⏳ '+fallback);
 let r;
 try{
  r=await fetch(path,{method:'POST',headers:{'X-HMU-Token':token,'X-HMU-Async':'1',...headers},body});
 }catch(e){
  if(e instanceof TypeError||e.message==='Failed to fetch'||(e.message&&e.message.includes('fetch'))){
   showOfflineModal();
  }
  throw e;
 }
 const init=await r.json();
 if(r.status===404&&path==='/export_folder')throw Error('Phiên HMU đang chạy chưa hỗ trợ xuất thư mục. Lưu công việc rồi mở lại đúng công việc bằng bản mới.');
 if(!r.ok){const err=Error(init.error||'Không thực hiện được');err.detail=init.error_detail;throw err}
 if(!init.async)return init;
 while(true){
  await new Promise(res=>setTimeout(res,350));
  let pr;
  try{
   pr=await fetch('/progress?task_id='+encodeURIComponent(init.task_id));
  }catch(e){
   if(e instanceof TypeError||e.message==='Failed to fetch'||(e.message&&e.message.includes('fetch'))){
    showOfflineModal();
   }
   throw e;
  }
  const pd=await pr.json();
  if(!pr.ok){const err=Error(pd.error||'Không lấy được trạng thái tác vụ');err.detail=pd.error_detail;throw err}
  if(pd.status==='error'){const err=Error(pd.error||'Lỗi xử lý bất đồng bộ');err.detail=pd.error_detail;throw err}
  if(pd.status==='done')return pd.result;
  if(pd.progress)status('⏳ '+pd.progress+(pd.elapsed?' ('+pd.elapsed+'s)':''));
 }
}
async function resumeTask(taskId){
 setWorking(true);
 status('⏳ Đang khôi phục tiến trình xử lý bất đồng bộ…');
 try{
  while(true){
   await new Promise(res=>setTimeout(res,350));
   const pr=await fetch('/progress?task_id='+encodeURIComponent(taskId));
   const pd=await pr.json();
   if(!pr.ok){const err=Error(pd.error||'Không lấy được trạng thái tác vụ');err.detail=pd.error_detail;throw err}
   if(pd.status==='error'){const err=Error(pd.error||'Lỗi xử lý bất đồng bộ');err.detail=pd.error_detail;throw err}
   if(pd.status==='done'){
    const sr=await fetch('/state');
    if(sr.ok){
     const s=await sr.json();
     if(s.token)token=s.token;
     if(s.workspace)applyWorkspace(s.workspace);
     acceptState(s);
    }
    notify('Tác vụ xử lý nền đã hoàn tất','success');
    return pd.result;
   }
   if(pd.progress)status('⏳ '+pd.progress+(pd.elapsed?' ('+pd.elapsed+'s)':''));
  }
 }catch(e){
  status('Lỗi: '+e.message,true);
  notify(formatErrorToast(e),'err');
 }finally{
  setWorking(false);
 }
}
function page(){return data.pages[pn]}
let framePending=false;function draw(){if(!framePending){framePending=true;requestAnimationFrame(()=>{framePending=false;paint()})}}
function paint(){if(!data||!img.complete)return;if(canvas.width!==img.naturalWidth)canvas.width=img.naturalWidth;if(canvas.height!==img.naturalHeight)canvas.height=img.naturalHeight;ctx.drawImage(img,0,0);if(previewOutput)return;const sx=canvas.width/page().width,sy=canvas.height/page().height;
 const rect=(r,color,fill,lw=2)=>{ctx.strokeStyle=color;ctx.lineWidth=lw;ctx.strokeRect(r[0]*sx,r[1]*sy,(r[2]-r[0])*sx,(r[3]-r[1])*sy);if(fill){ctx.fillStyle=color+'22';ctx.fillRect(r[0]*sx,r[1]*sy,(r[2]-r[0])*sx,(r[3]-r[1])*sy)}};
 page().proposals.slice().sort((a,b)=>a.selected-b.selected).forEach(q=>q.rects.forEach(r=>rect(r,q.selected?'#cc3333':'#bb8800',q.selected)));page().manual_rects.forEach(r=>rect(r,'#cc3333',true));if(preview)rect(preview,'#0055ff',false);
 if(focusedItemKey){
  if(focusedItemKey.startsWith('proposal:')){
   const fq=page().proposals.find(q=>'proposal:'+q.id===focusedItemKey);
   if(fq)fq.rects.forEach(r=>rect(r,'#175cd3',false,3));
  }else if(focusedItemKey.startsWith('manual:')){
   const mr=(page().manual_rects||[])[Number(focusedItemKey.slice(7))];
   if(mr)rect(mr,'#175cd3',false,3);
  }
 }
}
function updateSelectAllControl(){
 const proposals=(data&&data.pages&&page()?.proposals)||[];
 const total=proposals.length,selectedCount=proposals.filter(q=>q.selected).length;
 if($('proposalCountSummary'))$('proposalCountSummary').textContent='Đã chọn '+selectedCount+'/'+total+' mục';
 const btn=$('toggleSelectAllProposals');
 if(!btn)return;
 btn.disabled=working||total===0;
 const allSelected=total>0&&selectedCount===total;
 btn.textContent=allSelected?'☐ Bỏ chọn tất cả':'☑ Tích chọn tất cả'+(total?' ('+total+')':'');
}
function toggleAllProposals(){
 if(working||!data||!page()?.proposals?.length)return;
 const proposals=page().proposals;
 const shouldSelectAll=proposals.some(q=>!q.selected);
 if(!shouldSelectAll&&typeof window.confirm==='function'&&!window.confirm('Bỏ chọn tất cả '+proposals.length+' mục trên trang này? Các vùng máy đề xuất sẽ KHÔNG được che.'))return;
 proposals.forEach(q=>{q.selected=shouldSelectAll});
 page().reviewed=false;
 list();
 draw();
 saveSoon();
}
if($('toggleSelectAllProposals'))$('toggleSelectAllProposals').onclick=toggleAllProposals;
function focusItemInList(itemKey){
 focusedItemKey=itemKey||null;
 const box=$('items');
 if(!box||!box.children)return;
 let targetRow=null;
 Array.from(box.children).forEach(row=>{
  if(!row||!row.classList)return;
  const match=!!itemKey&&row.dataset&&row.dataset.itemKey===itemKey;
  row.classList.toggle('item-focused',match);
  if(match)targetRow=row;
 });
 if(!targetRow)return;
 if(typeof targetRow.scrollIntoView==='function')targetRow.scrollIntoView({behavior:'smooth',block:'nearest'});
}
function list(){const box=$('items');box.replaceChildren();page().proposals.forEach((q,i)=>{const row=document.createElement('label');row.className='item';row.dataset.itemKey='proposal:'+q.id;if(focusedItemKey===row.dataset.itemKey)row.classList.add('item-focused');const cb=document.createElement('input');cb.type='checkbox';cb.checked=q.selected;cb.onchange=()=>{q.selected=cb.checked;page().reviewed=false;focusedItemKey=row.dataset.itemKey;Array.from(box.children).forEach(r=>r.classList&&r.classList.toggle('item-focused',r===row));updateSelectAllControl();draw();saveSoon()};const t=document.createElement('span'),b=document.createElement('strong');b.textContent=kindLabel(q.kind)+(q.clinical_overlap?' ⚠ Trùng mã chuyên môn':'');t.append(b,document.createTextNode(q.text));if(q.rule||q.provenance){const detail=document.createElement('small');detail.style.display='block';detail.textContent='Nguồn: '+String(q.provenance||q.rule).replace(/^Tiêu chí \/deid: /,'Quy tắc khử: ');t.append(detail)}row.append(cb,t);box.append(row)});
page().manual_rects.forEach((r,i)=>{const row=document.createElement('div');row.className='item';row.dataset.itemKey='manual:'+i;if(focusedItemKey===row.dataset.itemKey)row.classList.add('item-focused');const b=document.createElement('button');b.textContent='Bỏ';b.onclick=()=>{page().manual_rects.splice(i,1);if(focusedItemKey===row.dataset.itemKey)focusedItemKey=null;page().reviewed=false;list();draw();saveSoon()};row.append(b,document.createTextNode('Vùng bổ sung '+(i+1)));box.append(row)});
updateSelectAllControl()}
function show(){if(!data)return;files=files.map(f=>f.job_id===data.job_id?{...f,reviewed:data.pages.filter(p=>p.reviewed).length}:f);const picker=$('caseFile');picker.replaceChildren();files.forEach(f=>{const o=document.createElement('option');o.value=f.index;o.textContent=caseFileLabel(f);o.selected=f.job_id===data.job_id;picker.append(o)});picker.classList.toggle('hide',!files.length);$('caseScope').classList.toggle('hide',!files.length);$('uploadInputs').classList.toggle('hide',!queueId);updateWorkspace();$('pageNo').value=pn+1;$('pageNo').max=data.pages.length;$('pageTotal').textContent='/ '+data.pages.length;$('note').value=page().note||'';img.onload=draw;img.onerror=()=>status('Không mở được ảnh PDF; có thể cần xuất và kiểm lại sau khi sửa vùng khử',true);img.src=previewOutput&&queueId?'/batch/preview?queue_id='+queueId+'&revision='+data.revision+'&page='+(pn+1):'/page/'+(pn+1)+'?job_id='+encodeURIComponent(data.job_id);$('compareOutput').textContent=previewOutput?'Xem ảnh nguồn':'Xem PDF đã khử';renderIssues();list();status('Đã duyệt '+data.pages.filter(p=>p.reviewed).length+'/'+data.pages.length+' trang · Trang '+(pn+1)+(page().reviewed?' đã duyệt':' chưa duyệt')+' · OCR: '+(data.ocr_pages_count||0)+' trang · Watermark bóc riêng: '+data.watermarks_removed.length)}
// Editing a handed-over file silently makes the delivered copy stale: say so once per file.
let warnedReleased=null;
function warnIfReleased(){const row=queueId&&batchRows.find(x=>x.id===queueId);if(row&&row.state==='READY'&&warnedReleased!==queueId){warnedReleased=queueId;notify('File này đã bàn giao. Sửa ở đây làm bản đã giao thành cũ: duyệt lại và xuất lại.','err')}}
// Background work (workspace approval, QC feedback) can raise the open file's revision: a page save then gets 409.
// Reload the file, keep the reviewer's boxes and note, take the server's selections and reviewed flag (the page changed
// under them, so it needs another look) and save once more.
async function savePageResyncing(patch){
 try{return await request('/save_page',JSON.stringify({...identity(),...patch}))}
 catch(e){
  if(e.status!==409||!queueId)throw e;
  const fresh=await request('/batch/open_job',JSON.stringify({queue_id:queueId}));
  const server=fresh.review.pages.find(x=>x.page===patch.page);
  if(!server||fresh.review.job_id!==data.job_id)throw e;
  data=fresh.review;server.manual_rects=patch.manual_rects;server.note=patch.note;
  notify('Dữ liệu file đã thay đổi ở nền: đã tải lại. Giữ vùng che tay và ghi chú; hãy kiểm tra lại các vùng chọn rồi duyệt lại trang này.','info');
  const saved=await request('/save_page',JSON.stringify({...identity(),page:patch.page,reviewed:server.reviewed,manual_rects:patch.manual_rects,note:patch.note,
   selections:server.proposals.map(q=>({id:q.id,selected:q.selected}))}));
  data.revision=saved.revision;show();
  return saved;
 }
}
let timer;function saveSoon(){warnIfReleased();dirty=true;editVersion++;clearTimeout(timer);timer=setTimeout(()=>save().catch(e=>{status(e.message,true);notify(formatErrorToast(e),'err')}),400)}
function save(force=false){clearTimeout(timer);if(!data||(!dirty&&!force))return saveQueue;const job=data.job_id,version=editVersion,p=page();const patch={page:p.page,reviewed:p.reviewed,manual_rects:structuredClone(p.manual_rects),note:p.note||'',selections:p.proposals.map(q=>({id:q.id,selected:q.selected}))};saveQueue=saveQueue.catch(()=>{}).then(async()=>{if(!data||data.job_id!==job)throw Error('Công việc đã thay đổi');const r=await savePageResyncing(patch);data.revision=r.revision;if(queueId){const br=batchRows.find(x=>x.id===queueId);if(br){br.reviewed_pages=data.pages.filter(x=>x.reviewed).length;br.revision=r.revision;renderBatch();updateBatchSummary()}}if(editVersion===version)dirty=false;const msg='Đã lưu · Đã duyệt '+data.pages.filter(p=>p.reviewed).length+'/'+data.pages.length+' trang';status(msg);if(force)notify(msg,'success')});return saveQueue}
async function flush(){setWorking(true);try{do{await save()}while(dirty)}finally{setWorking(false)}}
// A new page or file starts at its top, outside draw mode (a click would otherwise add a tiny box).
function resetPageView(){if(manual)$('mode').onclick();if(typeof canvas.scrollIntoView==='function'&&canvas.getBoundingClientRect().top<0)canvas.scrollIntoView({block:'start'})}
async function navigate(n){try{await flush();focusedItemKey=null;pn=Math.max(0,Math.min(data.pages.length-1,n));show();resetPageView();pushSessionMeta()}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}}
async function openCaseFile(i){try{await flush();setWorking(true);acceptState(await request('/select_file',JSON.stringify({...identity(),file_index:i})));const cur=files.find(f=>f.job_id===data?.job_id);notify('Đã chuyển sang file '+(cur?cur.name:'#'+i),'info')}catch(e){status(e.message,true);notify(formatErrorToast(e,files.find(f=>f.index===i)?.name),'err')}finally{setWorking(false)}}
function stepFile(delta){
 if(!data)return;
 if(queueId){
  const list=queueReviewRows();
  const idx=list.findIndex(r=>r.id===queueId)+delta;
  if(idx>=0&&idx<list.length)return openBatch(list[idx].id);
 }else{
  const idx=files.findIndex(f=>f.job_id===data.job_id)+delta;
  if(idx>=0&&idx<files.length)return openCaseFile(files[idx].index);
 }
}
$('caseFile').onchange=()=>openCaseFile(Number($('caseFile').value));
$('prevFile').onclick=()=>stepFile(-1);
$('nextFile').onclick=()=>stepFile(1);
function point(e){const r=canvas.getBoundingClientRect();return[(e.clientX-r.left)/r.width*page().width,(e.clientY-r.top)/r.height*page().height]}
canvas.onpointerdown=e=>{if(working||previewOutput)return;canvas.setPointerCapture(e.pointerId);start=point(e)};
canvas.onpointermove=e=>{if(manual&&start){let q=point(e);preview=[Math.min(start[0],q[0]),Math.min(start[1],q[1]),Math.max(start[0],q[0]),Math.max(start[1],q[1])];draw()}};
canvas.onpointerup=e=>{
 if(working||previewOutput)return;
 const q=point(e);
 let hitKey=null;
 if(manual&&preview&&preview[2]-preview[0]>2&&preview[3]-preview[1]>2){
  page().manual_rects.push(preview);
  page().reviewed=false;
  hitKey='manual:'+(page().manual_rects.length-1);
 }else if(!manual){
  const hit=page().proposals.find(x=>x.rects.some(r=>q[0]>=r[0]&&q[0]<=r[2]&&q[1]>=r[1]&&q[1]<=r[3]));
  if(hit){
   hit.selected=!hit.selected;
   page().reviewed=false;
   hitKey='proposal:'+hit.id;
  }else{
   const mIdx=(page().manual_rects||[]).findIndex(r=>q[0]>=r[0]&&q[0]<=r[2]&&q[1]>=r[1]&&q[1]<=r[3]);
   if(mIdx>=0){
    start=null;preview=null;
    focusItemInList('manual:'+mIdx);
    draw();
    return;
   }
  }
 }
 if(hitKey)focusedItemKey=hitKey;
 start=null;preview=null;
 list();
 if(hitKey)focusItemInList(hitKey);
 draw();
 saveSoon();
};
$('mode').onclick=()=>{manual=!manual;$('mode').textContent=manual?'Đang khoanh — nhấp để dừng':'Khoanh thêm vùng xóa';if(typeof syncShortcutHints==='function')syncShortcutHints()};
$('prev').onclick=()=>navigate(pn-1);$('next').onclick=()=>navigate(pn+1);$('pageNo').onchange=()=>navigate(Number($('pageNo').value)-1);
$('note').onchange=()=>{page().note=$('note').value;saveSoon()};$('done').onclick=async()=>{const donePage=pn+1;page().reviewed=true;saveSoon();await flush();if(!page().reviewed){notify('Trang '+donePage+' chưa được duyệt: dữ liệu file vừa đổi ở nền. Kiểm tra lại các vùng chọn rồi hãy duyệt lại trang này.','err');return}pn=Math.min(data.pages.length-1,pn+1);show();notify('Đã duyệt trang '+donePage,'success')};$('save').onclick=()=>save(true).catch(e=>{status(e.message,true);notify(formatErrorToast(e),'err')});
$('approveAll').onclick=async()=>{if(typeof window.confirm==='function'&&!window.confirm('Duyệt toàn bộ '+data.pages.length+' trang mà không xem từng trang? Trang scan/ảnh chụp cần che tay trước.'))return;try{await flush();setWorking(true);const r=await request('/approve_all',JSON.stringify(identity()));data=r.review;show();const msg='Đã duyệt toàn bộ '+data.pages.length+'/'+data.pages.length+' trang! Bạn có thể bấm Xuất PDF chính thức.';status(msg);notify(msg,'success')}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}finally{setWorking(false)}};
$('viewAudit').onclick=async()=>{const box=$('auditModal');if(!box.classList.contains('hide')){box.classList.add('hide');return}try{await flush();const job=data.job_id,revision=data.revision;const r=await fetch('/audit?job_id='+encodeURIComponent(job)+'&revision='+revision);if(!r.ok)throw Error('Trạng thái đã đổi; tải lại trang');const d=await r.json();if(!data||data.job_id!==job||data.revision!==revision)throw Error('Trạng thái đã đổi; mở lại báo cáo');box.textContent=d.markdown||'Chưa có báo cáo Markdown';box.classList.remove('hide')}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}};
$('newCase').onclick=async()=>{try{await flush()}catch(e){status(e.message,true);notify(formatErrorToast(e),'err');return}clearFileIssues();$('uploadInputs').classList.remove('hide');setMode('local');status('Chọn tệp PDF mới hoặc nhập đường dẫn ca bệnh bên trên')};
async function output(draft){try{await flush();setWorking(true);const scope=files.length&&$('wholeCase').checked?'case':'file';const r=await requestAsync('/export',JSON.stringify({...identity(),draft,scope}),{'Content-Type':'application/json'},'Đang xóa và dựng lại PDF…');$('download').classList.remove('hide');$('download').href='/download?job_id='+encodeURIComponent(data.job_id)+'&scope='+scope;$('download').download=r.file;const msg='Đã xuất '+(r.count||1)+' PDF · '+(draft?'Bản thử cần kiểm tra':'Cần QC bản đầu ra');status(msg);notify(msg,'success');$('busy').textContent='Sản phẩm đã kiểm tra nằm tại: '+r.directory;if(scope==='case')clearFileIssues();else clearFileIssue(activeFileName())}catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e),'err');reportFileError(e,activeFileName())}finally{setWorking(false)}}
$('draft').onclick=()=>queueId?batchReprocess():output(true);$('export').onclick=()=>queueId?batchRelease():output(false);
$('load').onclick=async()=>{const f=$('file').files[0];if(!f){status('Chọn tệp PDF trước',true);return}try{await flush();setWorking(true);$('busy').textContent='';const r=await requestAsync('/upload',f,{'Content-Type':'application/pdf','X-Study-ID':$('sid').value,'X-Original-Filename':encodeURIComponent(f.name)},'Đang đọc PDF (và chạy OCR bất đồng bộ nếu trang scan/vector)…');$('folderResult').replaceChildren();acceptState(r)}catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e,f.name),'err')}finally{setWorking(false)}};
$('loadPath').onclick=async()=>{
 const p=$('localPath').value.trim();
 if(!p){status('Nhập đường dẫn tệp PDF hoặc thư mục ca bệnh',true);return}
 try{
  await flush();
  setWorking(true);
  $('busy').textContent='';
  const dest=$('folderDestination').value.trim();
  const payload={path:p,study_id:$('sid').value};
  if(dest)payload.destination=dest;
  const r=await requestAsync('/open_path',JSON.stringify(payload),{'Content-Type':'application/json'},'Đang xử lý tự động bất đồng bộ (kèm OCR & XML seeds)…');
  $('folderResult').replaceChildren();
  acceptState(r);
  if(r.created_folders&&r.created_folders.length){
   notify('Đã tạo sẵn '+r.created_folders.length+' thư mục bệnh án trống trong Data_Deidentified','info');
  }
  if(r.batch_case){$('busy').textContent='Đã chuẩn bị '+r.files.length+' file PDF. Chọn từng file để duyệt rồi bấm Xuất thư mục các PDF đã duyệt tại khối phía trên.'}
  else if(r.resolved_path){$('busy').textContent='Đã mở ca bệnh (kèm XML seeds): '+r.resolved_path}
 }catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e,p.split(/[\\/]/).pop()),'err')}finally{setWorking(false)}
};
function batchButton(label,action){const b=document.createElement('button');b.textContent=label;b.onclick=action;b.disabled=working;return b}
function isHandReviewed(r){return r.state==='NEEDS_REVIEW'&&r.pages>0&&(r.reviewed_pages||0)>=r.pages}
function updateBatchSummary(coord){
 coord=coord||lastCoordinator;lastCoordinator=coord;
 const waiting=batchRows.filter(x=>x.state==='NEEDS_REVIEW'),handReviewed=waiting.filter(isHandReviewed).length,pending=waiting.length-handReviewed,ready=batchRows.filter(x=>x.state==='READY').length;
 $('batchStatus').textContent=batchRows.length+' file · '+(coord.active||0)+' đang chạy · '+pending+' chờ duyệt'+(handReviewed?' · '+handReviewed+' đã duyệt trang, chờ xử lý cảnh báo/bàn giao':'')+' · '+ready+' đã bàn giao. '+(coord.paused?'⏸ Hàng đợi đang TẠM DỪNG: bấm "Chạy/tiếp tục" để xử lý tiếp. ':'')+(coord.message||'');
}
let lastCoordinator={};
// batchLoaded: the queue answered at least once. issuesStateSig: the file states the workspace counters were last read for.
let batchLoaded=false,issuesStateSig=null;
function filteredBatchRows(){const filter=$('batchFilter').value;return batchRows.filter(r=>!filter||(filter==='HAND_REVIEWED'?isHandReviewed(r):r.state===filter&&!(filter==='NEEDS_REVIEW'&&isHandReviewed(r)))||(filter==='RUNNING'&&['PREPARING','EXPORTING','VERIFYING'].includes(r.state))||(filter==='FAILED'&&retryingIds.has(r.id)))}
// The list is polled every 2 s: rows whose data did not change are kept, so keyboard focus and clicks are not lost.
function activeBatchControl(box){const el=document.activeElement;for(const row of box.children){const col=Array.from(row.children).indexOf(el);if(col>=0)return {id:row.dataset.id,col}}return null}
function restoreBatchFocus(box,active){
 if(!active)return;
 const row=Array.from(box.children).find(x=>x.dataset.id===active.id),control=row&&row.children[active.col];
 if(control&&!control.disabled&&typeof control.focus==='function')control.focus();
}
function batchRow(r){
  const row=document.createElement('div');row.className='item';row.dataset.id=r.id;
  const check=document.createElement('input');check.type='checkbox';check.checked=batchSelected.has(r.id);check.disabled=working;check.setAttribute('aria-label','Chọn '+batchRowName(r));
  check.onchange=()=>{if(check.checked)batchSelected.add(r.id);else batchSelected.delete(r.id);renderBatch()};
  const errText=formatBatchRowError(r);
  const t=document.createElement('span');if(r.source_path)t.title=r.source_path;t.textContent=batchRowName(r)+' · '+r.pages+' trang · '+batchLabels[r.state]+(r.qc_status?' · QC: '+r.qc_status+' ('+r.warnings+' cảnh báo)':'')+issueSuffix(r.issues,r.unreadable_pages)+(errText?' · '+errText:'');row.append(check,t);
  if(['NEEDS_REVIEW','READY'].includes(r.state))row.append(batchButton('Mở / duyệt',()=>openBatch(r.id)));
  if(['FAILED','CANCELLED'].includes(r.state)){
   row.append(batchButton('Thử lại',()=>retryBatch([r.id])));
   if(r.can_open||r.source_path)row.append(batchButton(r.can_open?'Mở / duyệt':'Mở thử',()=>testFailedBatchFile(r)));
  }
  if(['QUEUED','PREPARING','EXPORTING','VERIFYING'].includes(r.state))row.append(batchButton('Hủy xử lý',()=>batchAction('/batch/cancel',{queue_id:r.id})));
  if(r.state==='DUPLICATE')row.append(batchButton('Mở bản gốc',()=>openBatch(r.duplicate_of)));
  row.append(batchButton('Xóa',()=>deleteBatch([r.id])));return row;
}
function renderBatch(){
 const box=$('batchList'),shown=new Map(Array.from(box.children).map(n=>[n.dataset.id,n])),active=activeBatchControl(box);
 const rows=filteredBatchRows().map(r=>{
  const sig=JSON.stringify([r,batchFolder(r),batchSelected.has(r.id),working]),old=shown.get(r.id);
  if(old&&old.dataset.sig===sig)return old;
  const row=batchRow(r);row.dataset.sig=sig;return row;
 });
 if(rows.length!==box.children.length||rows.some((n,i)=>n!==box.children[i])){box.replaceChildren(...rows);restoreBatchFocus(box,active)}
 // An empty list must say why: a filter without matches, or a queue that really is empty (not before its first load).
 const empty=$('batchEmpty'),filter=$('batchFilter'),chosen=filter.selectedOptions&&filter.selectedOptions[0];
 let emptyText='';
 if(!rows.length&&batchRows.length)emptyText='Không có file nào ở trạng thái "'+(chosen?chosen.textContent:(batchLabels[filter.value]||filter.value))+'". Chọn "Tất cả" ở ô Lọc để xem cả hàng đợi.';
 else if(!rows.length&&batchLoaded)emptyText='Hàng đợi đang trống: nhập đường dẫn rồi bấm "Thêm vào hàng đợi"'+(currentWorkspace?' hoặc bấm "Quét Data_Root (chỉ ca chưa xuất)".':'.');
 empty.textContent=emptyText;empty.classList.toggle('hide',!emptyText);
 const hasRetryableSelected=[...batchSelected].some(id=>{const row=batchRows.find(x=>x.id===id);return row&&['FAILED','CANCELLED'].includes(row.state)});
 $('batchSelectedCount').textContent=batchSelected.size+' đã chọn';
 if($('batchRetrySelected'))$('batchRetrySelected').disabled=working||!hasRetryableSelected;
 $('batchDeleteSelected').disabled=working||!batchSelected.size;
 updateFileNav();
 if(typeof syncShortcutHints==='function')syncShortcutHints();
}
async function refreshBatch(){
 try{
  const response=await fetch('/batch/status');
  const r=await response.json();
  if(!response.ok)throw Error(r.error);
  if(serverOffline){
   serverOffline=false;
   const offlineModal=$('offlineModal');
   if(offlineModal)offlineModal.classList.add('hide');
   const tab=workspaceMode;
   try{
    const sr=await fetch('/state');
    if(sr.ok){
     const s=await sr.json();
     if(s.token)token=s.token;
     if(s.workspace)applyWorkspace(s.workspace);
     await syncOfflineSnapshotIfNeeded(s);
     acceptState(s,true);
     // Without an open queue file the session says nothing about the tab: stay where the user was.
     if(!s.queue_id)setMode(tab);
    }
   }catch(_){}
   status('Đã kết nối lại máy chủ HMU thành công');
   notify('Đã kết nối lại máy chủ HMU thành công!','success');
  }
  batchRows=r.jobs||[];batchLoaded=true;
  const ids=new Set(batchRows.map(x=>x.id));
  for(const id of batchSelected)if(!ids.has(id))batchSelected.delete(id);
  for(const id of retryingIds)if(!ids.has(id))retryingIds.delete(id);
  for(const id of autoOpenedRetries)if(!ids.has(id))autoOpenedRetries.delete(id);
  for(const id of seenFailedJobs.keys())if(!ids.has(id))seenFailedJobs.delete(id);
  let autoOpenId=null;
  for(const j of batchRows){
   if(j.state==='FAILED'){
    const lastUpdated=seenFailedJobs.get(j.id);
    if(lastUpdated!==j.updated){
     seenFailedJobs.set(j.id,j.updated);
     notify(formatErrorToast(j.error_detail||j.error,j.source_name),'err');
    }
   // Not marked as handled while the approval dialog is open, so it still opens afterwards.
   }else if(wsShownDigest===null&&retryingIds.has(j.id)&&j.state==='NEEDS_REVIEW'&&!autoOpenedRetries.has(j.id)){
    autoOpenedRetries.add(j.id);
    if(!autoOpenId)autoOpenId=j.id;
   }
  }
  renderBatch();
  const wasActive=lastCoordinator.active;
  updateBatchSummary(r.coordinator);
  // The workspace counters follow the queue: when the file states change while nothing runs (an export, an error found while
  // adding, a delete) they are read again, once. While files run they wait for the run to stop.
  const stateSig=batchRows.map(x=>x.id+':'+x.state).join('|'),statesChanged=issuesStateSig!==null&&stateSig!==issuesStateSig;
  issuesStateSig=stateSig;
  if(currentWorkspace&&!lastCoordinator.active&&(wasActive>0||(statesChanged&&workspaceMode==='batch')))loadWorkspaceIssues();
  if(autoOpenId&&!dirty&&!working){
   await openBatch(autoOpenId);
  }
 }catch(e){
  $('batchStatus').textContent='Mất kết nối máy chủ ('+e.message+'). Hãy bật lại MO_CONG_CU.bat';
  const wasOffline=serverOffline;
  showOfflineModal('Mất kết nối máy chủ ('+e.message+'). Hãy bật lại MO_CONG_CU.bat');
  if(!wasOffline){
   notify('Mất kết nối tới máy chủ HMU! Vui lòng bật lại MO_CONG_CU.bat để tiếp tục.','err');
  }
 }
}
async function pollBatch(){await refreshBatch();setTimeout(pollBatch,2000)}
async function batchAction(path,body={}){try{const r=await request(path,JSON.stringify(body));
// Files just added must be in view: after an export the filter sits on "Đã bàn giao" and would hide them.
if(path==='/batch/enqueue'&&r&&r.ids&&r.ids.length)$('batchFilter').value='';
await refreshBatch();if(r&&r.cloned_folders&&r.cloned_folders.length){notify('Đã tạo sẵn '+r.cloned_folders.length+' thư mục bệnh án trống trong Data_Deidentified','info')}return r}catch(e){status(e.message,true);notify(formatErrorToast(e),'err');return null}}
async function retryBatch(ids){
 const retryable=ids.filter(id=>{const r=batchRows.find(x=>x.id===id);return !r||['FAILED','CANCELLED'].includes(r.state)});
 const targetIds=retryable.length?retryable:ids;
 if(!targetIds.length)return null;
 targetIds.forEach(id=>{retryingIds.add(id);autoOpenedRetries.delete(id);seenFailedJobs.delete(id)});
 const body=targetIds.length===1?{queue_id:targetIds[0]}:{queue_ids:targetIds};
 const r=await batchAction('/batch/retry',body);
 if(r&&r.retried&&r.retried.length){
  notify('Đã xếp hàng thử lại '+r.retried.length+' file và khởi động tiến trình xử lý','info');
 }
 return r;
}
async function testFailedBatchFile(r){
 if(!r)return;
 if(r.can_open||['NEEDS_REVIEW','READY'].includes(r.state)){
  return await openBatch(r.id);
 }
 if(!r.source_path)return;
 try{
  await flush();
  setWorking(true);
  $('busy').textContent='';
  const dest=$('folderDestination').value.trim();
  const payload={path:r.source_path,study_id:'TEST_'+r.id.slice(0,8)};
  if(dest)payload.destination=dest;
  const res=await requestAsync('/open_path',JSON.stringify(payload),{'Content-Type':'application/json'},'Đang mở thử file lỗi để kiểm tra…');
  $('folderResult').replaceChildren();
  acceptState(res);
  notify('Đã mở thử file: '+r.source_name,'info');
 }catch(e){
  status('Lỗi: '+e.message,true);
  notify(formatErrorToast(e,r.source_name),'err');
 }finally{
  setWorking(false);
 }
}
async function openBatch(id){try{await flush();setWorking(true);const r=await request('/batch/open_job',JSON.stringify({queue_id:id}));acceptState(r);resetPageView();$('pageNo').focus();notify('Đã mở hồ sơ trong hàng đợi','info')}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}finally{setWorking(false)}}
async function loadBatchQc(){if(!queueId||!data)return;const id=queueId,job=data.job_id,revision=data.revision;try{const r=await fetch('/batch/qc?queue_id='+id+'&revision='+revision);const qc=await r.json();if(queueId!==id||!data||data.job_id!==job||data.revision!==revision)return;if(!r.ok)throw Error(qc.error);if(qc.stale){batchIssues=[];renderIssues();$('qcStatus').textContent=qc.message;$('download').classList.add('hide');return}batchIssues=qc.issues;renderIssues();$('download').classList.remove('hide');$('download').href='/batch/pdf?queue_id='+id+'&revision='+revision;$('download').download=qc.filename||'CASE_'+id.slice(0,16)+'_DRAFT.pdf'}catch(e){if(queueId===id){batchIssues=[];renderIssues();$('qcStatus').textContent=e.message;$('download').classList.add('hide')}}}
function renderIssues(){const box=$('qcIssues');if(!box)return;box.replaceChildren();$('batchReview').classList.toggle('hide',!queueId||workspaceMode!=='batch');$('qcStatus').textContent=batchIssues.filter(f=>!f.resolved).length+' cảnh báo chưa xử lý. Kiểm toàn bộ trang, kể cả trang không có cờ.';batchIssues.forEach(f=>{const row=document.createElement('div');row.className='item';const t=document.createElement('span');t.textContent='Trang '+f.page+' · '+kindLabel(f.kind)+' · '+f.text+(f.resolved?' · Đã xác nhận':'');row.append(t,batchButton('Đến trang',()=>navigate(f.page-1)));if(!f.resolved)row.append(batchButton('Xác nhận giữ',async()=>{await flush();const reason=$('qcReason').value,reviewer=$('qcReviewer').value;const r=await batchAction('/batch/resolve_finding',{queue_id:queueId,revision:data.revision,finding_id:f.id,reason,reviewer});if(r)await loadBatchQc()}));box.append(row)})}
async function batchReprocess(){try{await flush();const r=await batchAction('/batch/reprocess',{queue_id:queueId,revision:data.revision});if(r){$('download').classList.add('hide');const msg='Đã xếp hàng xuất lại và kiểm PDF. Có thể mở file khác để duyệt.';status(msg);notify(msg,'info')}}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}}
// Workspace warning list and the mandatory-consent dialog that approves it as a whole. Server strings go in as text only.
// Reviewers read Vietnamese; unknown kinds fall back to the code.
const KIND_VI={PATIENT_NAME:'Tên bệnh nhân',PATIENT_NAME_REVIEW:'Tên bệnh nhân (cần xem)',HEALTHCARE_STAFF_NAME:'Tên nhân viên y tế',PERSON_NAME:'Tên người',PERSON_NAME_UNCLASSIFIED:'Tên người (chưa rõ vai trò)',RELATIVE_NAME:'Tên người nhà',
 ADDRESS_VN:'Địa chỉ',DATE_OF_BIRTH:'Ngày sinh',YEAR_OF_BIRTH:'Năm sinh',PATIENT_AGE:'Tuổi',PHONE_NUMBER_VN:'Số điện thoại',CONTACT_PHONE:'Số điện thoại',EMAIL:'Email',NATIONAL_ID:'Số CCCD/CMND',
 HEALTH_INSURANCE_ID:'Mã BHYT',MEDICAL_RECORD_ID:'Mã hồ sơ/bệnh án',PATIENT_ID:'Mã người bệnh',SIGNATURE_IMAGE:'Chữ ký',SIGNATURE_REGION:'Vùng chữ ký',CODE_IMAGE:'Mã vạch/QR',SCAN_PAGE:'Trang scan (che toàn trang)',BARCODE_CANDIDATE:'Mã vạch (nghi)',
 QR_VECTOR_CANDIDATE:'Mã QR (nghi)',IMAGE_REVIEW:'Ảnh cần xem',HOSPITAL_LOGO:'Logo bệnh viện',HOSPITAL_HEADER:'Tiêu đề bệnh viện',WATERMARK_TEXT:'Chữ chìm',CONTEXT_REQUIRED:'Cần xem ngữ cảnh',OCR_UNREADABLE:'Trang OCR không đọc được'};
function kindLabel(k){return KIND_VI[k]||k}
function wsNode(tag,className,text){const n=document.createElement(tag);n.className=className;if(text!==undefined)n.textContent=text;return n}
// Files with unseen scan pages are masked by hand first; the server skips them too.
function wsOpenFiles(){return (wsIssues?.files||[]).filter(f=>['BLOCKED','NEEDS_EYE','READY_TO_APPROVE'].includes(f.category))}
function wsTodo(){return wsOpenFiles().filter(f=>!f.scan_pages.length)}
function wsApproveBlock(){
 const running=wsIssues?.counts.RUNNING;
 if(running>0)return 'Còn '+running+' file chờ hoặc đang xử lý; xử lý xong rồi duyệt.';
 if(wsTodo().length)return '';
 if(wsOpenFiles().length)return 'Các file còn lại có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó.';
 return wsIssues?.counts.APPROVED?'Đã duyệt '+wsIssues.counts.APPROVED+' file, chờ xuất: bấm "Xuất các PDF đã duyệt".':'Không có file nào để duyệt.';
}
function updateApproveButton(){$('wsApproveConfirm').disabled=working||wsApproving||!($('wsConsent').checked&&$('wsReviewer').value.trim().length>=2)}
// setWorking(false) re-enables every control, so the two approve buttons are recomputed after it.
function syncWorkspaceApproval(){
 const block=wsIssues?wsApproveBlock():'';
 $('wsApprove').disabled=working||wsApproving||!wsIssues||!!block;
 $('wsApproveHint').textContent=block;
 updateApproveButton();
}
function wsFileRow(f){
 const row=wsNode('div','item'),name=wsNode('span','');
 name.append(wsNode('strong','',f.source_name),wsNode('small','muted',f.folder));
 row.append(name);
 f.issues.forEach(i=>row.append(wsNode('span','ws-chip','tr.'+i.page+' '+kindLabel(i.kind))));
 f.scan_pages.forEach(n=>row.append(wsNode('span','ws-chip','trang scan '+n)));
 if(f.category==='NOT_EXPORTABLE'&&f.reason)row.append(wsNode('span','muted',f.reason));
 return row;
}
function renderWorkspaceIssues(){
 $('wsIssuesPanel').classList.remove('hide');
 const patterns=$('wsPatterns'),box=$('wsIssuesList');
 patterns.replaceChildren();box.replaceChildren();
 syncWorkspaceApproval();
 if(!wsIssues)return;
 const c=wsIssues.counts;
 $('wsIssuesSummary').textContent='Bị chặn: '+c.BLOCKED+' · Không xuất được: '+c.NOT_EXPORTABLE+' · Cần xem trang scan: '+c.NEEDS_EYE+' · Chờ/đang xử lý: '+c.RUNNING+' · Sẵn sàng duyệt: '+c.READY_TO_APPROVE+' · Đã duyệt, chờ xuất: '+(c.APPROVED||0)+' · Đã xuất: '+c.RELEASED;
 wsIssues.patterns.filter(p=>p.files>=3).forEach(p=>patterns.append(wsNode('p','',kindLabel(p.kind)+' · '+p.reason+' — '+p.files+' file (nhiều file cùng mẫu: có thể là lỗi nhận diện)')));
 wsIssues.files.forEach(f=>{
  const row=wsFileRow(f),first=f.issues[0]?.page??f.scan_pages[0];
  if(['NEEDS_REVIEW','READY'].includes(f.state))row.append(batchButton('Mở',async()=>{await openBatch(f.id);if(queueId===f.id&&first)navigate(first-1)}));
  const regions=f.issues.filter(i=>i.kind!=='OCR_UNREADABLE');
  if(regions.length){
   const crops=wsNode('div','ws-crop');let added=false;
   row.append(batchButton('Xem vùng',()=>{
    if(added)return;
    added=true;
    regions.forEach(i=>{
     const crop=document.createElement('img');
     crop.loading='lazy';
     crop.alt='Vùng cảnh báo tr.'+i.page+' '+i.kind;
     crop.src='/batch/issue_crop?queue_id='+encodeURIComponent(f.id)+'&finding_id='+encodeURIComponent(i.id);
     crops.append(crop);
    });
   }),crops);
  }
  box.append(row);
 });
}
async function loadWorkspaceIssues(){
 const seq=++wsLoadSeq;
 let next=null,error='';
 try{
  const response=await fetch('/batch/workspace_issues');
  const body=await response.json();
  if(!response.ok||!body.counts)throw Error(body.error||'Phản hồi không hợp lệ');
  next=body;
 }catch(e){error=e.message}
 if(seq!==wsLoadSeq)return;
 wsIssues=next;
 renderWorkspaceIssues();
 if(!next)$('wsIssuesSummary').textContent='Không tải được danh sách cảnh báo: '+error;
 // Consent covers exactly the list that was shown: a different one is redrawn unticked.
 if(wsShownDigest!==null&&!wsApproving&&wsIssues?.digest!==wsShownDigest)openWorkspaceApproval();
}
let wsOpener=null;
function closeWorkspaceApproval(){
 if(wsApproving)return;
 wsShownDigest=null;
 $('wsApproveDialog').classList.add('hide');
 if(wsOpener&&typeof wsOpener.focus==='function')wsOpener.focus();
 wsOpener=null;
}
function openWorkspaceApproval(){
 if(!wsIssues||wsApproveBlock()){closeWorkspaceApproval();return}
 const todo=wsTodo(),warned=todo.filter(f=>f.issues.length).length,scans=wsOpenFiles().length-todo.length;
 if(wsShownDigest===null&&typeof document!=='undefined')wsOpener=document.activeElement;
 wsShownDigest=wsIssues.digest;
 // Only the sentences that apply: no "0 file …" lines.
 const notExportable=wsIssues.counts.NOT_EXPORTABLE;
 $('wsApproveText').textContent='Sẽ duyệt '+todo.length+' file.'
  +(warned?' '+warned+' file còn cảnh báo sẽ được ghi là đã chấp nhận và vẫn được xuất dù CHƯA chắc che sạch.':' Không file nào còn cảnh báo.')
  +(notExportable?' '+notExportable+' file không xuất được sẽ bị bỏ qua.':'')
  +(scans?' '+scans+' file có trang scan/ảnh chụp chưa xem sẽ KHÔNG được duyệt: mở file, che tay rồi duyệt các trang đó.':'');
 $('wsApproveList').replaceChildren();
 $('wsApproveList').append(...todo.map(wsFileRow));
 $('wsConsent').checked=false;
 updateApproveButton();
 $('wsApproveDialog').classList.remove('hide');
 $('wsReviewer').focus();
}
async function confirmWorkspaceApproval(){
 const reviewer=$('wsReviewer').value.trim(),digest=wsShownDigest;
 if(wsApproving||digest===null||!$('wsConsent').checked||reviewer.length<2)return;
 wsApproving=true;
 let r=null;
 try{
  await flush();
  setWorking(true);
  $('busy').textContent='⏳ Đang duyệt toàn bộ workspace…';
  r=await request('/batch/approve_workspace',JSON.stringify({reviewer,consent:true,digest}),{'Content-Type':'application/json'});
 }catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e),'err')}
 finally{wsApproving=false;$('busy').textContent='';setWorking(false)}
 if(!r){
  $('wsConsent').checked=false;
  updateApproveButton();
  await loadWorkspaceIssues();
  return;
 }
 closeWorkspaceApproval();
 // The record file is written every time (who approved, when, which list): with no accepted warning it is a record, not a list.
 const message='Đã duyệt '+r.approved+' file'+(r.accepted_files.length?' ('+r.accepted_files.length+' file chấp nhận cảnh báo). Danh sách: ':', không có cảnh báo nào cần chấp nhận. Biên bản duyệt: ')+r.report+'. Bấm "Xuất các PDF đã duyệt" để xuất.';
 const skipped=r.skipped.length?' Bỏ qua '+r.skipped.length+' file: '+r.skipped.map(s=>s.source_name+' — '+s.reason).join('; '):'';
 await refreshBatch();
 // Approval bumps revisions: reload the open job (before the messages, which opening would overwrite).
 if(queueId&&!dirty)await openBatch(queueId);
 showResult($('batchResult'),message,r.skipped,batchReviewAction);
 status(message);
 notify(message+skipped,'success');
 await loadWorkspaceIssues();
}
// ---- Duyệt cả ca (Ca đang mở) ----
let caseSummary=null,caseShownDigest=null,caseApproving=false,caseOpener=null;
const CASE_SCAN_REASON='Có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó';
const caseReviewAction=item=>files.some(f=>f.index===item.index)?()=>openCaseFile(item.index):null;
// setWorking(false) re-enables every control, so both buttons are recomputed after it (see updateWorkspace).
function syncCaseApproval(){
 const open=$('caseApprove');
 if(!open)return;
 open.classList.toggle('hide',!(!!data&&!queueId&&workspaceMode==='local'&&files.length>0));
 open.disabled=working||caseApproving;
 $('caseApproveConfirm').disabled=working||caseApproving||!($('caseConsent').checked&&$('caseReviewer').value.trim().length>=2);
}
async function loadCaseSummary(){
 try{
  const response=await fetch('/case/approval_summary?job_id='+encodeURIComponent(data.job_id));
  const body=await response.json();
  if(!response.ok||!body.files)throw Error(body.error||'Phản hồi không hợp lệ');
  caseSummary=body;
  return body;
 }catch(e){
  caseSummary=null;
  status('Lỗi: '+e.message,true);
  notify('Không tải được danh sách file của ca: '+e.message,'err');
  return null;
 }
}
function caseFileRow(f){
 const row=wsNode('div','item'),name=wsNode('span','');
 name.append(wsNode('strong','',f.name),wsNode('small','muted',f.pages+' trang'));
 row.append(name);
 if(f.unreviewed)row.append(wsNode('span','ws-chip',f.unreviewed+' trang chưa duyệt'));
 f.scan_pages.forEach(n=>row.append(wsNode('span','ws-chip','trang scan '+n)));
 if(f.unselected)row.append(wsNode('span','ws-chip',f.unselected+' vùng đề xuất đang bỏ chọn'));
 if(!f.unreviewed)row.append(wsNode('span','muted','Đã duyệt đủ'));
 if(f.category==='NEEDS_EYE')row.append(batchButton('Mở',()=>openCaseScan(f)));
 return row;
}
async function openCaseScan(f){
 closeCaseApproval();
 await openCaseFile(f.index);
 if(data&&f.scan_pages.length)navigate(f.scan_pages[0]-1);
}
function closeCaseApproval(){
 if(caseApproving)return;
 caseShownDigest=null;
 $('caseApproveDialog').classList.add('hide');
 if(caseOpener&&typeof caseOpener.focus==='function')caseOpener.focus();
 caseOpener=null;
}
function openCaseApproval(){
 const s=caseSummary;
 if(!s){closeCaseApproval();return}
 const todo=s.files.filter(f=>f.category==='READY_TO_APPROVE'),eye=s.files.filter(f=>f.category==='NEEDS_EYE'),done=s.files.length-todo.length-eye.length;
 if(!todo.length){
  closeCaseApproval();
  if(eye.length){
   const msg='Các file còn lại có trang scan/ảnh chụp chưa xem: mở file, che tay rồi duyệt các trang đó.';
   showResult($('folderResult'),msg,eye.map(f=>({index:f.index,source_name:f.name,reason:CASE_SCAN_REASON+' (trang '+f.scan_pages.join(', ')+')'})),caseReviewAction);
   status(msg);
   notify(msg,'info');
  }else{
   const msg='Tất cả '+s.files.length+' file trong ca đã được duyệt. Bấm "Xuất các PDF đã duyệt" để xuất.';
   status(msg);
   notify(msg,'success');
  }
  return;
 }
 caseShownDigest=s.digest;
 $('caseApproveText').textContent='Sẽ duyệt '+todo.length+'/'+s.files.length+' file (đánh dấu '+todo.reduce((n,f)=>n+f.unreviewed,0)+' trang chưa xem là đã duyệt).'
  +(eye.length?' '+eye.length+' file có trang scan/ảnh chụp chưa xem sẽ KHÔNG được duyệt: mở file, che tay rồi duyệt các trang đó.':'')
  +(done?' '+done+' file đã duyệt đủ.':'');
 $('caseApproveList').replaceChildren();
 $('caseApproveList').append(...todo.map(caseFileRow),...eye.map(caseFileRow));
 $('caseConsent').checked=false;
 syncCaseApproval();
 $('caseApproveDialog').classList.remove('hide');
 $('caseReviewer').focus();
}
async function confirmCaseApproval(){
 const reviewer=$('caseReviewer').value.trim(),digest=caseShownDigest;
 if(caseApproving||digest===null||!$('caseConsent').checked||reviewer.length<2)return;
 caseApproving=true;
 $('caseApproveConfirm').textContent='Đang duyệt…';
 $('caseApproveDialog').setAttribute('aria-busy','true');
 let r=null;
 try{
  await flush();
  setWorking(true);
  $('busy').textContent='⏳ Đang duyệt cả ca…';
  r=await request('/case/approve',JSON.stringify({...identity(),reviewer,consent:true,digest}),{'Content-Type':'application/json'});
 }catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e),'err')}
 finally{
  caseApproving=false;
  $('busy').textContent='';
  $('caseApproveConfirm').textContent='Đồng ý và duyệt cả ca';
  $('caseApproveDialog').setAttribute('aria-busy','false');
  setWorking(false);
 }
 if(!r){
  // The list may have changed (or the refusal came from a stale revision): show the current one, consent again.
  $('caseConsent').checked=false;
  syncCaseApproval();
  await loadCaseSummary();
  openCaseApproval();
  return;
 }
 acceptState(r,pn);
 closeCaseApproval();
 const failed=r.skipped||[],eyes=r.scan_skipped||[];
 const message=r.approved>0
  ?'Đã duyệt '+r.approved+' file trong ca.'+(r.already?' '+r.already+' file đã duyệt trước đó.':'')+' Bấm "Xuất các PDF đã duyệt" để xuất.'
  :'Không duyệt được file nào trong ca.';
 showResult($('folderResult'),message,[...failed,...eyes],caseReviewAction);
 status(message,!r.approved);
 notify(message,r.approved>0?'success':'err');
 if(failed.length||eyes.length){
  const parts=[];
  if(eyes.length)parts.push(eyes.length+' file có trang scan/ảnh chụp cần che tay');
  if(failed.length)parts.push(failed.length+' file lỗi');
  notify('Chưa duyệt '+(failed.length+eyes.length)+' file: '+parts.join(', ')+'. Xem danh sách ở phần xuất thư mục bên dưới.',failed.length?'err':'info');
 }
}
$('caseApprove').onclick=async()=>{
 if(!data||queueId||working||caseApproving)return;
 caseOpener=document.activeElement;
 try{await flush()}catch(e){status(e.message,true);notify(formatErrorToast(e),'err');return}
 let s=null;
 try{
  setWorking(true);
  $('busy').textContent='⏳ Đang kiểm tra danh sách file của ca…';
  s=await loadCaseSummary();
 }finally{$('busy').textContent='';setWorking(false)}
 if(s)openCaseApproval();
};
$('caseApproveCancel').onclick=()=>closeCaseApproval();
$('caseApproveConfirm').onclick=()=>confirmCaseApproval();
$('caseConsent').onchange=()=>syncCaseApproval();
$('caseReviewer').oninput=()=>syncCaseApproval();
function showDelivered(){
 $('batchFilter').value='READY';
 renderBatch();
 $('batchPanel').scrollIntoView?.({block:'start'});
}
async function batchRelease(){
 try{
  await flush();
  setWorking(true);
  const result=await batchAction('/batch/release',{queue_id:queueId,revision:data.revision});
  if(result){
   await loadBatchQc();
   $('download').download=result.output.split(/[\\/]/).pop();
   showDelivered();
   const msg='Đã bàn giao PDF: '+result.directory;
   status(msg);
   notify(msg,'success');
  }
 }catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}finally{setWorking(false)}
}
function showResult(box,message,items,reviewAction){
 box.replaceChildren();
 const summary=document.createElement('p');
 summary.textContent=message;
 box.append(summary);
 for(const item of items){
  const line=document.createElement('div');
  line.className='item';
  const text=document.createElement('span');
  text.textContent=item.source_name+' — '+item.reason+issueSuffix(item.issues);
  line.append(text);
  const action=reviewAction(item);
  if(action)line.append(batchButton('Mở / duyệt',action));
  box.append(line);
 }
}
function batchReviewAction(item){
 const row=batchRows.find(r=>r.id===item.id);
 if(row&&['NEEDS_REVIEW','READY','DUPLICATE'].includes(row.state))return ()=>openBatch(row.duplicate_of||row.id);
}
async function deleteBatch(ids){
 if(!ids.length||!window.confirm('Xóa '+ids.length+' mục khỏi hàng đợi và dọn dữ liệu làm việc? File gốc và PDF đã bàn giao được giữ. Mục đang chạy cần hủy và đợi dừng trước. Không thể khôi phục vùng duyệt đã xóa.'))return;
 try{
  await flush();setWorking(true);const r=await request('/batch/delete',JSON.stringify({queue_ids:ids}));
  if(r.active_deleted){data=null;queueId=null;files=[];batchIssues=[];dirty=false;clearTimeout(timer);$('workflow').classList.add('hide');$('batchReview').classList.add('hide');$('download').classList.add('hide');$('auditModal').classList.add('hide');$('auditModal').textContent='';$('uploadInputs').classList.remove('hide');$('upload').classList.remove('hide')}
  await refreshBatch();const message='Đã xóa '+r.deleted.length+' mục; '+r.skipped.length+' mục chưa xóa.';showResult($('batchResult'),message,r.skipped,batchReviewAction);status(message);
 }catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}finally{setWorking(false)}
}
function batchPaths(){return $('batchPaths').value.split(/\r?\n/).map(p=>p.trim()).filter(Boolean)}
async function pickFolder(targetId,appendMode=false){
 const el=$(targetId);
 const current=el.value.trim();
 const initial_dir=appendMode?(current.split(/\r?\n/).map(p=>p.trim()).filter(Boolean).at(-1)||''):current;
 try{
  const r=await request('/pick_folder',JSON.stringify({initial_dir}));
  if(r&&r.path){
   if(appendMode){
    el.value=current?current+'\n'+r.path:r.path;
   }else{
    el.value=r.path;
    if(targetId==='folderDestination')folderDestinations[workspaceMode]=r.path;
   }
   pushSessionMeta();
   notify('Đã chọn thư mục: '+r.path,'info');
  }
 }catch(e){status('Lỗi: '+e.message,true);notify(formatErrorToast(e),'err')}
}
$('pickLocalFolder').onclick=()=>pickFolder('localPath',false);
$('pickBatchFolder').onclick=()=>pickFolder('batchPaths',true);
$('pickDestFolder').onclick=()=>pickFolder('folderDestination',false);
async function exportFolder(){
 const batch=workspaceMode==='batch';
 if(!batch&&(!data||queueId)){status('Mở PDF hoặc thư mục của một ca để xuất',true);return}
 try{
  await flush();
  setWorking(true);
  const destination=$('folderDestination').value.trim();
  let result,count;
  if(batch){
   $('busy').textContent='⏳ Đang quét Data_Deidentified và xuất file chưa có…';
   result=await request('/batch/release_folder',JSON.stringify({paths:batchPaths(),destination}));
   count=result.exported.length;
   await refreshBatch();
   const released=result.exported.find(x=>x.id===queueId);
   if(released){
    await loadBatchQc();
    $('download').download=released.output.split(/[\\/]/).pop();
   }
   if(result.comparisons&&result.comparisons.length){
    result.comparisons.forEach(c=>{
     const copyName=(c.target_folder||'').split(/[\\/]/).pop();
     notify('Phát hiện bản xuất trước! Đã tạo bản sao đối chiếu: '+copyName+' (giữ nguyên thư mục gốc)','info',10000);
    });
   }
  }else{
   result=await requestAsync('/export_folder',JSON.stringify({...identity(),destination}),{'Content-Type':'application/json'},'Đang xuất thư mục các PDF đã duyệt…');
   count=result.count;
   if(result.copied_for_comparison){
    const copyName=(result.directory||'').split(/[\\/]/).pop();
    notify('Phát hiện bản xuất trước! Đã tạo bản sao đối chiếu: '+copyName+' (giữ nguyên thư mục gốc)','info',10000);
   }
  }
  // Workspace export: files already in Data_Deidentified were skipped, the copy there stays in every case. stale = not
  // "bàn giao" any more: source replaced on disk, edited after that export (NEEDS_REVIEW) or never finished in this queue.
  const already=(batch&&result.already)||[],changed=a=>!!a.source_changed,edited=a=>!changed(a)&&a.stale&&(!a.state||a.state==='NEEDS_REVIEW');
  const changedCount=already.filter(changed).length,staleCount=already.filter(edited).length;
  const unfinishedCount=already.filter(a=>a.stale&&!changed(a)&&!edited(a)).length,oldCopies=changedCount+staleCount;
  const nothingNew=batch&&!count&&!result.pending.length&&already.length>0;
  const message=nothingNew?(oldCopies?'Không xuất thêm file nào: '+oldCopies+' file trong Data_Deidentified đang là bản cũ.':'Không có file mới cần xuất: tất cả đã có trong Data_Deidentified.')
   :'Đã xuất '+count+' PDF.'+(result.directory?' Thư mục: '+result.directory:'')+' Còn '+result.pending.length+' file chưa đủ điều kiện.'+(already.length?' Bỏ qua '+already.length+' file đã có (không tạo bản _Copy).':'');
  // "BN_01/a.pdf": the same file name exists in every patient folder.
  const alreadyRows=[...already].sort((a,b)=>b.stale-a.stale).slice(0,200).map(a=>({id:a.id,source_name:a.rel||a.source_name,issues:[],
   reason:changed(a)?'Bản ở đích là bản cũ: file nguồn đã đổi':edited(a)?'Đã có ở đích nhưng đã sửa sau lần xuất':a.stale?'Đã có ở đích; bản trong hàng đợi chưa xử lý xong':'Đã có trong Data_Deidentified — bỏ qua'}));
  if(already.length>alreadyRows.length)alreadyRows.push({source_name:'… và '+(already.length-alreadyRows.length)+' file khác',reason:'Đã có trong Data_Deidentified — bỏ qua',issues:[]});
  const reviewAction=batch?batchReviewAction:item=>files.some(f=>f.index===item.index)?()=>openCaseFile(item.index):null;
  // "BN_01/ho_so.pdf", as above: a bare name does not say whose file it is.
  const pending=result.pending.map(p=>p.rel?{...p,source_name:p.rel}:p);
  // Order matters: deleting the old copy before the new one is ready leaves the patient folder without the file.
  const advice=[];
  if(changedCount)advice.push(changedCount+' file nguồn đã đổi, bản ở đích vẫn là bản cũ. Muốn thay, làm theo thứ tự: bấm "Thêm vào hàng đợi" rồi "Chạy / tiếp tục" → duyệt → xóa bản cũ trong Data_Deidentified → "Xuất các PDF đã duyệt".');
  if(staleCount)advice.push(staleCount+' file đã sửa sau lần xuất, bản ở đích vẫn là bản cũ. Muốn thay, làm theo thứ tự: mở file đó → "Xuất PDF thử" → duyệt lại → xóa bản cũ trong Data_Deidentified → "Xuất các PDF đã duyệt".');
  const full=[message,...advice].join(' ');
  showResult($('folderResult'),full,[...pending,...alreadyRows],reviewAction);
  fileIssues.clear();
  for(const item of pending){
   const w=item.where||{},first=item.issues&&item.issues[0];
   fileIssues.set(item.source_name,{file:item.source_name,page:w.page||(w.pages&&w.pages[0])||(first&&first.page)||null,multiPage:!!(w.pages&&w.pages.length),
    message:item.reason+issueSuffix(item.issues),action:reviewAction(item)});
  }
  renderFileIssues();
  status(full,!!result.pending.length);
  exportStatusText=full;
  notify(message,result.pending.length||nothingNew?'info':'success');
  advice.forEach(t=>notify(t,'err'));
  if(unfinishedCount)notify(unfinishedCount+' file đã có ở đích nên không xuất lại; bản tương ứng trong hàng đợi chưa xử lý xong, có thể xóa khỏi hàng đợi nếu không cần.','info');
  if(batch&&count)showDelivered();
 }catch(e){status(e.message,true);notify(formatErrorToast(e),'err');reportFileError(e,null)}finally{if(batch)$('busy').textContent='';setWorking(false)}
}
// ---- Quét Data_Root (chỉ ca chưa xuất): xem trước kết quả, rồi mới thêm phần còn thiếu vào hàng đợi ----
let rootScanOpen=false,rootScanOpener=null,rootScanBusy=false;
const ROOT_SCAN_LABEL={NEW:'Mới',EMPTY_TARGET:'Thư mục đích trống — sẽ xử lý',PARTIAL:'Thiếu file',DONE:'Đã có đủ — bỏ qua',NO_PDF:'Không có PDF'};
const ROOT_SCAN_ORDER=['PARTIAL','EMPTY_TARGET','NEW','NO_PDF','DONE'];
const ROOT_SCAN_MAX_ROWS=300;
function rootScanRow(f){
 const row=wsNode('div','item'),name=wsNode('span','');
 name.append(wsNode('strong','',f.name||'(PDF rời trong Data_Root)'));
 row.append(name,wsNode('span','ws-chip root-scan-'+f.status.toLowerCase(),ROOT_SCAN_LABEL[f.status]||f.status));
 if(f.total)row.append(wsNode('span','muted',f.existing+'/'+f.total+' file đã có'));
 return row;
}
function openRootScan(r){
 const c=r.counts,changed=r.changed||[],queued=r.queued||0,toAdd=Math.max(0,c.new_files-queued),withPdf=c.NEW+c.EMPTY_TARGET+c.PARTIAL+c.DONE;
 if(!c.total_files){
  const msg='Data_Root không có PDF nào: chép thư mục bệnh án vào '+(r.data_root||'Data_Root')+' rồi quét lại.'+(c.NO_PDF?' Có '+c.NO_PDF+' thư mục chưa có file PDF.':'');
  status(msg,true);notify(msg,'err');
  return;
 }
 const notes=[];
 let message;
 if(!c.new_files){
  message=changed.length?'Không có file mới, nhưng '+changed.length+' file nguồn đã đổi so với bản trong Data_Deidentified.'
   :'Không có ca mới: tất cả '+withPdf+' thư mục bệnh án đã có đủ trong Data_Deidentified.';
 }else if(!toAdd){
  message=c.new_files+' file chưa có trong Data_Deidentified đã nằm sẵn trong hàng đợi (không thêm lại).';
  // READY rows are approved already: they only need exporting.
  const ready=Math.min(r.queued_ready||0,queued);
  if(ready>=queued)notes.push('Các file này đã duyệt xong: bấm "Xuất các PDF đã duyệt" để ghi vào Data_Deidentified.');
  else if(ready)notes.push(ready+' file đã duyệt xong: bấm "Xuất các PDF đã duyệt". Các file còn lại: bấm "Chạy / tiếp tục" để xử lý, duyệt xong rồi xuất.');
  else notes.push('Bấm "Chạy / tiếp tục" để xử lý, duyệt xong bấm "Xuất các PDF đã duyệt" để ghi vào Data_Deidentified.');
 }else{
  message='Tìm thấy '+withPdf+' thư mục có PDF: '+c.NEW+' mới, '+c.EMPTY_TARGET+' có thư mục đích trống, '+c.PARTIAL+' còn thiếu file, '+c.DONE+' đã có đủ (bỏ qua). Sẽ thêm '+toAdd+' file vào hàng đợi; bỏ qua '+c.existing_files+' file đã xuất.'
   +(queued?' '+queued+' file đã nằm sẵn trong hàng đợi, không thêm lại.':'');
  if(c.EMPTY_TARGET)notes.push('Thư mục đích trống (hoặc chỉ có manifest.json) vẫn được nhận.');
  if(c.PARTIAL)notes.push('Ca còn thiếu file chỉ nhận đúng file thiếu, ghi vào thư mục đã có.');
 }
 if(c.NO_PDF)notes.push(c.NO_PDF+' thư mục không có file PDF (bỏ qua).');
 if(changed.length)notes.unshift('File nguồn đã đổi, bản trong Data_Deidentified là bản cũ: '+changed.slice(0,20).join(', ')+(changed.length>20?' … và '+(changed.length-20)+' file khác':'')+'. Muốn thay: xóa file đó trong Data_Deidentified rồi quét lại.');
 const list=[...r.folders].sort((a,b)=>ROOT_SCAN_ORDER.indexOf(a.status)-ROOT_SCAN_ORDER.indexOf(b.status));
 const rows=list.slice(0,ROOT_SCAN_MAX_ROWS).map(rootScanRow);
 if(list.length>ROOT_SCAN_MAX_ROWS)rows.push(wsNode('p','muted','… và '+(list.length-ROOT_SCAN_MAX_ROWS)+' thư mục khác'));
 status(message);
 $('rootScanText').textContent=message;
 $('rootScanNote').textContent=notes.join(' ');
 $('rootScanList').replaceChildren(...rows);
 $('rootScanConfirm').textContent='Thêm '+toAdd+' file vào hàng đợi';
 $('rootScanConfirm').classList.toggle('hide',!toAdd);
 rootScanOpener=$('scanWorkspaceRoot');
 rootScanOpen=true;
 $('rootScanDialog').classList.remove('hide');
 (toAdd?$('rootScanConfirm'):$('rootScanCancel')).focus();
}
function closeRootScan(){
 if(rootScanBusy)return;
 rootScanOpen=false;
 $('rootScanDialog').classList.add('hide');
 if(rootScanOpener&&typeof rootScanOpener.focus==='function')rootScanOpener.focus();
}
async function confirmRootScan(){
 if(rootScanBusy||!rootScanOpen||!currentWorkspace||!currentWorkspace.data_root)return;
 rootScanBusy=true;
 let r=null;
 try{
  setWorking(true);
  $('busy').textContent='⏳ Đang thêm file chưa có vào hàng đợi…';
  r=await batchAction('/batch/enqueue',{paths:[currentWorkspace.data_root],skip_existing:true});
 }finally{rootScanBusy=false;$('busy').textContent='';setWorking(false)}
 if(!r){
  // batchAction already showed the error toast; the dialog stays so the user can read it and try again.
  $('rootScanNote').textContent='Không thêm được file vào hàng đợi: '+$('status').textContent.replace(/[.\s]+$/,'')+'. Bấm "Đóng" rồi quét lại để cập nhật.';
  return;
 }
 closeRootScan();
 const scan=r.scan||{},queued=scan.queued||0,added=r.ids.length-queued,existing=(scan.counts&&scan.counts.existing_files)||0;
 let message,type='success';
 if(!r.ids.length){
  message='Không còn file mới: Data_Deidentified đã thay đổi trong lúc xem. Bấm quét lại để cập nhật.';
  type='info';
 }else if(added<=0){
  message='Các file này đã nằm sẵn trong hàng đợi nên không thêm lại. Bấm "Chạy / tiếp tục" để xử lý.';
  type='info';
 }else{
  message='Đã thêm '+added+' file mới vào hàng đợi (bỏ qua '+existing+' file đã có'+(queued?'; '+queued+' file đã nằm sẵn trong hàng đợi':'')+'). Bấm "Chạy / tiếp tục" để xử lý.';
 }
 status(message);
 notify(message,type);
}
$('exportFolder').onclick=exportFolder;
// Old servers send no counts: every returned id then counts as added.
function enqueueMessage(r){
 const added=r.added??r.ids.length,skipped=[r.already_queued&&r.already_queued+' file đã nằm trong hàng đợi',r.already_exported&&r.already_exported+' file đã có trong Data_Deidentified'].filter(Boolean).join(', ');
 return (added?'Đã thêm '+added+' file mới vào hàng đợi':'Không có file mới để thêm')+(skipped?' (bỏ qua '+skipped+')':'')+(added?'. Bấm "Chạy / tiếp tục" để xử lý.':'.');
}
$('batchAdd').onclick=async()=>{
 const dest=$('folderDestination').value.trim();
 const r=await batchAction('/batch/enqueue',{paths:batchPaths(),...(dest?{destination:dest}:{})});
 if(r){const m=enqueueMessage(r);status(m);notify(m,(r.added??r.ids.length)?'success':'info')}
 return r;
};
$('batchSelectAll').onclick=()=>{filteredBatchRows().forEach(r=>batchSelected.add(r.id));renderBatch()};$('batchClearSelection').onclick=()=>{batchSelected.clear();renderBatch()};
if($('batchRetrySelected'))$('batchRetrySelected').onclick=()=>retryBatch([...batchSelected]);
$('batchDeleteSelected').onclick=()=>deleteBatch([...batchSelected]);
$('batchStart').onclick=async()=>{if(await batchAction('/batch/resume'))notify('Đã cho hàng đợi chạy tiếp','info')};$('batchPause').onclick=async()=>{if(await batchAction('/batch/pause'))notify('Đã tạm dừng nhận file mới; file đang chạy vẫn chạy xong','info')};$('batchFilter').onchange=()=>{if($('batchFilter').value!=='FAILED'){retryingIds.clear();autoOpenedRetries.clear()}renderBatch()};
$('refreshQc').onclick=async()=>{try{await flush();await loadBatchQc()}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}};
$('compareOutput').onclick=async()=>{try{await flush();previewOutput=!previewOutput;show()}catch(e){status(e.message,true);notify(formatErrorToast(e),'err')}};
const BUTTON_CONTAINERS = {
 compareOutput: 'batchReview',
 refreshQc: 'batchReview',
 batchStart: 'batchPanel',
 batchPause: 'batchPanel',
 batchSelectAll: 'batchPanel',
 batchClearSelection: 'batchPanel',
 batchRetrySelected: 'batchPanel',
 batchDeleteSelected: 'batchPanel',
 pickBatchFolder: 'batchPanel',
 batchAdd: 'batchPanel',
 prevFile: 'workflow',
 nextFile: 'workflow',
 prev: 'workflow',
 next: 'workflow',
 mode: 'workflow',
 done: 'workflow',
 approveAll: 'workflow',
 viewAudit: 'workflow',
 save: 'workflow',
 draft: 'workflow',
 export: 'workflow',
 newCase: 'workflow',
 load: 'upload',
 pickLocalFolder: 'upload',
 loadPath: 'upload',
 pickDestFolder: 'folderPanel',
 exportFolder: 'folderPanel'
};

const GLOBAL_SHORTCUTS = [
 { code: 'Digit1', key: '1', id: 'localMode', row: 'global', desc: 'Ca đang mở' },
 { code: 'Digit2', key: '2', id: 'batchMode', row: 'global', desc: 'Hàng đợi' },
 { code: 'Digit3', key: '3', id: 'newCase', row: 'global', desc: 'Mở ca khác' }
];

const CONTEXT_SHORTCUTS = {
 workflow: [
  { code: 'Space', key: 'Space', id: 'done', row: 'space', desc: 'Đã duyệt trang này' },
  { code: 'KeyA', key: 'A', altCode: 'ArrowLeft', id: 'prev', row: 'home', desc: 'Trang trước' },
  { code: 'KeyS', key: 'S', id: 'mode', row: 'home', desc: 'Khoanh thêm vùng xóa' },
  { code: 'KeyD', key: 'D', altCode: 'ArrowRight', id: 'next', row: 'home', desc: 'Trang sau' },
  { code: 'KeyF', key: 'F', id: 'approveAll', row: 'home', desc: 'Duyệt tất cả trang' },
  { code: 'KeyQ', key: 'Q', id: 'prevFile', row: 'top', desc: 'File trước' },
  { code: 'KeyW', key: 'W', id: 'save', row: 'top', desc: 'Lưu' },
  { code: 'KeyE', key: 'E', id: 'nextFile', row: 'top', desc: 'File sau' },
  { code: 'KeyR', key: 'R', id: 'compareOutput', row: 'top', desc: 'Xem ảnh / PDF đã khử' },
  { code: 'KeyZ', key: 'Z', id: 'viewAudit', row: 'bottom', desc: 'Báo cáo Markdown' },
  { code: 'KeyX', key: 'X', id: 'draft', row: 'bottom', desc: 'Xuất PDF thử' },
  { code: 'KeyC', key: 'C', id: 'export', row: 'bottom', desc: 'Xuất PDF chính thức' },
  { code: 'KeyV', key: 'V', id: 'exportFolder', row: 'bottom', desc: 'Xuất cả thư mục' }
 ],
 batch: [
  { code: 'Space', key: 'Space', id: 'batchStart', row: 'space', desc: 'Chạy / tiếp tục' },
  { code: 'KeyA', key: 'A', id: 'batchSelectAll', row: 'home', desc: 'Chọn tất cả' },
  { code: 'KeyS', key: 'S', id: 'batchPause', row: 'home', desc: 'Tạm dừng nhận file' },
  { code: 'KeyD', key: 'D', id: 'batchClearSelection', row: 'home', desc: 'Bỏ chọn' },
  { code: 'KeyF', key: 'F', id: 'batchRetrySelected', row: 'home', desc: 'Thử lại đã chọn' },
  { code: 'KeyQ', key: 'Q', id: 'pickBatchFolder', row: 'top', desc: 'Chọn thư mục' },
  { code: 'KeyE', key: 'E', id: 'batchAdd', row: 'top', desc: 'Thêm vào hàng đợi' },
  { code: 'KeyX', key: 'X', id: 'batchDeleteSelected', row: 'bottom', desc: 'Xóa đã chọn' },
  { code: 'KeyV', key: 'V', id: 'exportFolder', row: 'bottom', desc: 'Xuất các PDF đã duyệt' }
 ],
 upload: [
  { code: 'Space', key: 'Space', id: 'loadPath', fallbackId: 'load', row: 'space', desc: 'Xử lý đường dẫn / Mở PDF' },
  { code: 'KeyQ', key: 'Q', id: 'pickLocalFolder', row: 'top', desc: 'Chọn thư mục' },
  { code: 'KeyW', key: 'W', id: 'load', row: 'top', desc: 'Mở PDF' }
 ]
};

const ROW_PRIORITY = { space: 4, home: 3, top: 2, bottom: 1, global: 0 };

function getShortcutContext() {
 const isReviewing = !!data && (workspaceMode === 'batch' === !!queueId);
 if (isReviewing) return 'workflow';
 if (workspaceMode === 'batch') return 'batch';
 return 'upload';
}

function isButtonActionable(id) {
 if (working) return false;
 const el = $(id);
 if (!el || el.disabled) return false;
 if (el.classList && typeof el.classList.contains === 'function' && el.classList.contains('hide')) return false;
 const containerId = BUTTON_CONTAINERS[id];
 if (containerId) {
  const container = $(containerId);
  if (container && container.classList && typeof container.classList.contains === 'function' && container.classList.contains('hide')) {
   return false;
  }
 }
 return true;
}

function resolveShortcutTarget(item) {
 if (!item) return null;
 if (isButtonActionable(item.id)) return item.id;
 if (item.fallbackId && isButtonActionable(item.fallbackId)) return item.fallbackId;
 return null;
}

function flashShortcutTarget(elOrId) {
 const el = typeof elOrId === 'string' ? $(elOrId) : elOrId;
 if (!el || !el.classList) return;
 el.classList.add('kbd-active');
 setTimeout(() => {
  el.classList.remove('kbd-active');
 }, 140);
}

function triggerShortcutButton(id) {
 if (!isButtonActionable(id)) return false;
 flashShortcutTarget(id);
 const el = $(id);
 if (el) {
  if (typeof el.onclick === 'function') el.onclick();
  else if (typeof el.click === 'function') el.click();
 }
 return true;
}

function isInputElement(el) {
 if (!el) return false;
 const tag = (el.tagName || '').toUpperCase();
 return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!el.isContentEditable;
}

function removeChildKbd(btn) {
 if (!btn || !btn.children) return;
 // Real DOM `children` is a live HTMLCollection (not an Array): snapshot it before removing.
 Array.from(btn.children).forEach(c => {
  if (c && c.className === 'kbd-hint' && typeof c.remove === 'function') c.remove();
 });
}

function syncShortcutHints() {
 const currentCtx = getShortcutContext();
 const allShortcuts = [...GLOBAL_SHORTCUTS, ...(CONTEXT_SHORTCUTS[currentCtx] || [])];
 const buttonShortcuts = new Map();
 allShortcuts.forEach(item => {
  const targetId = item.id;
  if (!targetId) return;
  const existing = buttonShortcuts.get(targetId);
  const curPrio = ROW_PRIORITY[item.row] || 0;
  const exPrio = existing ? (ROW_PRIORITY[existing.row] || 0) : -1;
  if (!existing || curPrio > exPrio) {
   buttonShortcuts.set(targetId, item);
  }
 });

 const allKnownIds = new Set();
 GLOBAL_SHORTCUTS.forEach(s => allKnownIds.add(s.id));
 Object.values(CONTEXT_SHORTCUTS).forEach(list => list.forEach(s => {
  allKnownIds.add(s.id);
  if (s.fallbackId) allKnownIds.add(s.fallbackId);
 }));

 allKnownIds.forEach(id => {
  const btn = $(id);
  if (!btn) return;
  const item = buttonShortcuts.get(id);
  removeChildKbd(btn);
  if (item) {
   btn.setAttribute('aria-keyshortcuts', item.key);
   btn.setAttribute('title', (item.desc ? item.desc + ' ' : '') + '(Phím ' + item.key + ')');
   const kbd = document.createElement('kbd');
   kbd.className = 'kbd-hint';
   kbd.textContent = item.key;
   btn.append(kbd);
  } else {
   if (typeof btn.removeAttribute === 'function') btn.removeAttribute('aria-keyshortcuts');
   else if (btn.attributes) delete btn.attributes['aria-keyshortcuts'];
  }
 });

 const grid = $('shortcutGrid');
 if (grid) {
  if (typeof grid.replaceChildren === 'function') grid.replaceChildren();
  const ctxList = CONTEXT_SHORTCUTS[currentCtx] || [];
  ctxList.forEach(item => {
   const keyEl = document.createElement('div');
   keyEl.className = 'ergo-key';
   if (item.row === 'home') keyEl.classList.add('home-row');
   if (item.row === 'space') keyEl.classList.add('space-bar');
   const targetId = resolveShortcutTarget(item);
   if (!targetId) keyEl.classList.add('inactive');
   else {
    keyEl.onclick = () => {
     const tid = resolveShortcutTarget(item);
     if (tid) triggerShortcutButton(tid);
    };
   }
   const kbd = document.createElement('kbd');
   kbd.className = 'kbd-hint';
   kbd.textContent = item.key;
   const descSpan = document.createElement('span');
   descSpan.textContent = item.desc;
   keyEl.append(kbd, descSpan);
   grid.append(keyEl);
  });
 }

 const badge = $('shortcutContextBadge');
 if (badge) {
  const badges = {
   workflow: 'Chế độ: Duyệt ca',
   batch: 'Chế độ: Hàng đợi',
   upload: 'Chế độ: Mở ca'
  };
  badge.textContent = badges[currentCtx] || 'Chế độ: Mở ca';
 }
}

function handleShortcutKeydown(e) {
 if (!e) return;
 if (e.isComposing) return;
 const offlineModal = $('offlineModal');
 if (offlineModal && offlineModal.classList && typeof offlineModal.classList.contains === 'function' && !offlineModal.classList.contains('hide')) return;

 // "Kết quả quét Data_Root" dialog: modal too; Escape means "Đóng".
 if (rootScanOpen) {
  const escape = e.code === 'Escape' || e.key === 'Escape';
  if (escape || ((e.ctrlKey || e.metaKey) && e.code === 'KeyS')) e.preventDefault();
  if (escape) closeRootScan();
  if (e.key === 'Tab' && typeof document.querySelectorAll === 'function') {
   const ctrls = Array.from(document.querySelectorAll('#rootScanDialog button')).filter(c => !c.disabled && !c.classList.contains('hide'));
   const at = ctrls.indexOf(document.activeElement), next = e.shiftKey ? (at <= 0 ? ctrls.length - 1 : at - 1) : (at + 1) % ctrls.length;
   if (ctrls.length) { e.preventDefault(); ctrls[next].focus(); }
  }
  return;
 }

 // Approval dialog is modal: all global shortcuts (Ctrl+S included) are locked and Escape means "Hủy".
 if (wsShownDigest !== null) {
  const escape = e.code === 'Escape' || e.key === 'Escape';
  if (escape || ((e.ctrlKey || e.metaKey) && e.code === 'KeyS')) e.preventDefault();
  if (escape) closeWorkspaceApproval();
  // Keep Tab inside the dialog: wrap between its first and last enabled control.
  if (e.key === 'Tab' && typeof document.querySelectorAll === 'function') {
   const ctrls = Array.from(document.querySelectorAll('#wsApproveDialog input, #wsApproveDialog button')).filter(c => !c.disabled);
   const at = ctrls.indexOf(document.activeElement), next = e.shiftKey ? (at <= 0 ? ctrls.length - 1 : at - 1) : (at + 1) % ctrls.length;
   if (ctrls.length) { e.preventDefault(); ctrls[next].focus(); }
  }
  return;
 }

 // "Duyệt cả ca" dialog: same modal rules as the workspace approval dialog.
 if (caseShownDigest !== null) {
  const escape = e.code === 'Escape' || e.key === 'Escape';
  if (escape || ((e.ctrlKey || e.metaKey) && e.code === 'KeyS')) e.preventDefault();
  if (escape) closeCaseApproval();
  if (e.key === 'Tab' && typeof document.querySelectorAll === 'function') {
   const ctrls = Array.from(document.querySelectorAll('#caseApproveDialog input, #caseApproveDialog button')).filter(c => !c.disabled);
   const at = ctrls.indexOf(document.activeElement), next = e.shiftKey ? (at <= 0 ? ctrls.length - 1 : at - 1) : (at + 1) % ctrls.length;
   if (ctrls.length) { e.preventDefault(); ctrls[next].focus(); }
  }
  return;
 }

 const isSaveCombo = (e.ctrlKey || e.metaKey) && !e.altKey && e.code === 'KeyS';
 if (isSaveCombo) {
  e.preventDefault();
  triggerShortcutButton('save');
  return;
 }

 if (e.code === 'Escape' || e.key === 'Escape') {
  let handled = false;
  const target = isInputElement(e.target) ? e.target : (isInputElement(document.activeElement) ? document.activeElement : null);
  if (target) {
   if (typeof target.blur === 'function') target.blur();
   handled = true;
  }
  if (manual) {
   manual = false;
   const modeBtn = $('mode');
   if (modeBtn) modeBtn.textContent = 'Khoanh thêm vùng xóa';
   syncShortcutHints();
   handled = true;
  }
  const auditModal = $('auditModal');
  if (auditModal && auditModal.classList && typeof auditModal.classList.contains === 'function' && !auditModal.classList.contains('hide')) {
   auditModal.classList.add('hide');
   handled = true;
  }
  const updateModal = $('updateModal');
  if (updateModal && updateModal.classList && typeof updateModal.classList.contains === 'function' && !updateModal.classList.contains('hide')) {
   updateModal.classList.add('hide');
   handled = true;
  }
  if (handled) {
   e.preventDefault();
  }
  return;
 }

 const updateModal = $('updateModal');
 if (updateModal && updateModal.classList && typeof updateModal.classList.contains === 'function' && !updateModal.classList.contains('hide')) {
  return;
 }

 const target = isInputElement(e.target) ? e.target : (isInputElement(document.activeElement) ? document.activeElement : null);
 if (target) return;
 if (e.ctrlKey || e.metaKey || e.altKey) return;
 if (e.repeat) return;
 if (working) return;

 if (e.code === 'Backquote' || e.key === '`') {
  e.preventDefault();
  const pad = $('shortcutPad');
  if (pad && pad.classList) {
   pad.classList.toggle('hide');
   const toggleBtn = $('toggleShortcutPad');
   if (toggleBtn) {
    toggleBtn.setAttribute('aria-expanded', String(!pad.classList.contains('hide')));
   }
  }
  return;
 }

 const globalMatch = GLOBAL_SHORTCUTS.find(s => s.code === e.code || (s.altCode && s.altCode === e.code));
 if (globalMatch) {
  const targetId = resolveShortcutTarget(globalMatch);
  if (targetId) {
   e.preventDefault();
   triggerShortcutButton(targetId);
   return;
  }
 }

 const currentCtx = getShortcutContext();
 const contextList = CONTEXT_SHORTCUTS[currentCtx] || [];
 const ctxMatch = contextList.find(s => s.code === e.code || (s.altCode && s.altCode === e.code));
 if (ctxMatch) {
  const targetId = resolveShortcutTarget(ctxMatch);
  if (targetId) {
   e.preventDefault();
   triggerShortcutButton(targetId);
   return;
  }
 }
}

window.addEventListener('keydown', handleShortcutKeydown);
if ($('batchPaths')) {}
if ($('toggleShortcutPad')) {
 $('toggleShortcutPad').onclick = () => {
  const pad = $('shortcutPad');
  if (pad && pad.classList) {
   pad.classList.toggle('hide');
   $('toggleShortcutPad').setAttribute('aria-expanded', String(!pad.classList.contains('hide')));
  }
 };
}
if ($('saveOfflineSession')) {
 $('saveOfflineSession').onclick = () => saveOfflineSnapshot();
}
if ($('dismissOfflineModal')) {
 $('dismissOfflineModal').onclick = () => dismissOfflinePrompt();
}
addInputListener($('localPath'), () => pushSessionMeta());
addInputListener($('folderDestination'), () => pushSessionMeta());
addInputListener($('sid'), () => pushSessionMeta());
addInputListener($('wholeCase'), () => pushSessionMeta());

let updateStatusCache = null;

function escapeHtml(str) {
 if (!str) return '';
 return String(str).replace(/[&<>"']/g, m => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
 }[m]));
}

function formatVersionBadge(current) {
 return current && current.short_commit ? current.short_commit : 'chưa xác định';
}

function renderUpdateCurrentInfo(current) {
 const box = $('updateCurrentInfo');
 if (!box) return;
 box.replaceChildren();
 const row1 = document.createElement('div');
 row1.innerHTML = current && current.short_commit
  ? `<strong>Phiên bản hiện tại:</strong> <code>${escapeHtml(current.short_commit)}</code>`
  : '<strong>Phiên bản hiện tại:</strong> chưa xác định <span class="muted small">(chưa từng cập nhật bằng công cụ này)</span>';
 box.append(row1);
 if (current && current.installed_at) {
  const row2 = document.createElement('div');
  row2.className = 'muted small';
  row2.textContent = `Cập nhật lúc: ${current.installed_at}`;
  box.append(row2);
 }
}

function renderComparisonStatus(check) {
 const box = $('updateComparisonStatus');
 if (!box) return;
 box.className = 'update-status-block';
 if (!check) {
  box.textContent = 'Bấm "Kiểm tra & cập nhật" để so với bản mới nhất trên GitHub.';
  return;
 }
 if (check.update_available) {
  box.classList.add('has-update');
  box.textContent = `⭐ Có bản mới ${check.latest_short_commit} trên nhánh dev-2.0.`;
  return;
 }
 box.classList.add('up-to-date');
 box.textContent = '✅ Bạn đang dùng bản mới nhất.';
}

function showCurrentVersion(current) {
 if ($('versionBadge')) $('versionBadge').textContent = 'Phiên bản: ' + formatVersionBadge(current);
 if ($('btnRollbackPrev')) $('btnRollbackPrev').disabled = !(current && current.can_rollback);
 renderUpdateCurrentInfo(current);
}

async function loadUpdateStatus() {
 try {
  const res = await fetch('/update/status');
  if (!res.ok) return;
  const data = await res.json();
  if (!data || !data.current) return;
  updateStatusCache = data;
  showCurrentVersion(data.current);
  if ($('updateComparisonStatus') && !$('updateComparisonStatus').textContent) renderComparisonStatus(null);
 } catch (_) {}
}

async function waitForServerRestart(pollInterval = 1000, maxAttempts = 30) {
 const notice = $('updateRestartNotice');
 if (notice) {
  notice.textContent = 'Đang khởi động lại phiên bản mới... Vui lòng đợi trong giây lát.';
  notice.classList.remove('hide');
 }
 const modal = $('updateModal');
 if (modal && typeof modal.querySelectorAll === 'function') {
  modal.querySelectorAll('button, select').forEach(b => { if (b.id !== 'closeUpdateModal') b.disabled = true; });
 }
 for (let i = 0; i < maxAttempts; i++) {
  if (pollInterval > 0) {
   await new Promise(r => setTimeout(r, pollInterval));
  }
  try {
   const res = await fetch('/update/status');
   if (res && res.ok) {
    if (window.location && typeof window.location.reload === 'function') {
     window.location.reload();
    }
    return true;
   }
  } catch (_) {}
 }
 if (notice) {
  notice.textContent = 'Server khởi động lại lâu hơn dự kiến. Hãy kiểm tra màn hình Terminal hoặc tải lại trang.';
 }
 return false;
}

async function sendUpdate(path, progressText, doneMessage) {
 const notice = $('updateRestartNotice');
 if (notice) {
  notice.textContent = progressText;
  notice.classList.remove('hide');
 }
 try {
  const res = await fetch(path, {
   method: 'POST',
   headers: { 'Content-Type': 'application/json', 'X-HMU-Token': token },
   body: JSON.stringify({ restart: true })
  });
  if (!res.ok) {
   const err = await res.json().catch(() => ({}));
   throw Error(err.error || 'Lỗi khi đổi phiên bản');
  }
  const data = await res.json();
  if (data.restarting) {
   await waitForServerRestart();
   return;
  }
  if (notice) notice.classList.add('hide');
  notify(data.result && data.result.status === 'noop' ? 'Bạn đang dùng bản mới nhất' : doneMessage, 'success');
  await loadUpdateStatus();
 } catch (e) {
  if (notice) notice.classList.add('hide');
  status(e.message, true);
  notify(formatErrorToast(e), 'err');
 }
}

async function checkAndUpdate() {
 const btn = $('btnCheckUpdate');
 const oldText = btn ? btn.textContent : '';
 if (btn) { btn.disabled = true; btn.textContent = 'Đang kiểm tra…'; }
 try {
  const res = await fetch('/update/check', {
   method: 'POST',
   headers: { 'Content-Type': 'application/json', 'X-HMU-Token': token },
   body: '{}'
  });
  if (!res.ok) {
   const err = await res.json().catch(() => ({}));
   throw Error(err.error || 'Lỗi khi kiểm tra bản cập nhật');
  }
  const check = await res.json();
  showCurrentVersion(check.current);
  renderComparisonStatus(check);
  if (!check.update_available) {
   notify('Bạn đang dùng bản mới nhất', 'success');
   return;
  }
  if (typeof window.confirm === 'function' && !window.confirm(`Có bản mới (${check.latest_short_commit}). Cập nhật ngay? Công cụ sẽ tự khởi động lại.`)) return;
  await sendUpdate('/update/apply', 'Đang tải và cài bản mới...', 'Đã cập nhật bản mới nhất');
 } catch (e) {
  status(e.message, true);
  notify(formatErrorToast(e), 'err');
  if ($('updateComparisonStatus')) $('updateComparisonStatus').textContent = '⚠️ Lỗi kiểm tra: ' + e.message;
 } finally {
  if (btn) { btn.disabled = false; btn.textContent = oldText; }
 }
}

async function rollbackVersion() {
 if (typeof window.confirm === 'function' && !window.confirm('Xác nhận quay lại phiên bản trước? Công cụ sẽ tự khởi động lại.')) return;
 await sendUpdate('/update/rollback', 'Đang quay lại phiên bản trước...', 'Đã quay lại phiên bản trước');
}

if ($('openUpdateModal')) {
 $('openUpdateModal').onclick = () => {
  const modal = $('updateModal');
  if (modal) modal.classList.remove('hide');
  if (!updateStatusCache) loadUpdateStatus();
 };
}
if ($('closeUpdateModal')) {
 $('closeUpdateModal').onclick = () => {
  const modal = $('updateModal');
  if (modal) modal.classList.add('hide');
 };
}
if ($('btnCheckUpdate')) {
 $('btnCheckUpdate').onclick = () => checkAndUpdate();
}
if ($('btnRollbackPrev')) {
 $('btnRollbackPrev').onclick = () => rollbackVersion();
}

syncShortcutHints();
loadUpdateStatus().catch(() => {});
fetch('/state').then(r=>{if(!r.ok)throw Error('Không đọc được phiên HMU');return r.json()}).then(async s=>{token=s.token;if(s.workspace)applyWorkspace(s.workspace);await syncOfflineSnapshotIfNeeded(s);acceptState(s,true);if(s.active_task?.status==='running'&&s.active_task.task_id)resumeTask(s.active_task.task_id);pollBatch()}).catch(e=>{showOfflineModal('Không kết nối được máy chủ HMU. Hãy bật MO_CONG_CU.bat');status(e.message,true);notify(formatErrorToast(e),'err');pollBatch()});
