let workspaceMode='local';
const folderDestinations={local:'',batch:''};
let exportStatusText='';
let queueId=null,batchRows=[],batchIssues=[],previewOutput=false;
const batchSelected=new Set(),retryingIds=new Set(),autoOpenedRetries=new Set();
const batchLabels={QUEUED:'Chờ xử lý',PREPARING:'Đang phân tích',EXPORTING:'Đang khử / xuất',VERIFYING:'Đang kiểm PDF',NEEDS_REVIEW:'Chờ duyệt',READY:'Đã bàn giao',FAILED:'Lỗi',CANCELLING:'Đang dừng tiến trình',CANCELLED:'Đã hủy',DUPLICATE:'Trùng nội dung',DELETING:'Xóa chưa xong — thử Xóa lại'};
let platform=null;
// /state names the platform; when it has not answered (the boot failed) a Linux browser (not Android) stands for the Linux tool.
const linuxBrowser=()=>{const ua=globalThis.navigator?.userAgent||'';return /Linux/.test(ua)&&!/Android/.test(ua)};
const launcherName=()=>(platform||(linuxBrowser()?'linux':'windows'))==='linux'?'bash mo_cong_cu.sh':'MO_CONG_CU.bat';
// The static page carries the Windows texts; only on Linux (/state: platform) they are swapped at boot.
// Absolute examples: the server does not expand '~', so a typed '~/KetQua' would become a folder named '~' inside the tool folder.
function applyPlatform(p){
 platform=p==='linux'?'linux':'windows';
 if(platform!=='linux')return;
 $('workspaceHeading').textContent='NixOS Desktop Workspace';
 $('batchPaths').placeholder='/home/<user>/HoSo/Dot01';
 $('localPath').placeholder='/home/<user>/HoSo/CaBenh';
 $('folderDestination').placeholder='/home/<user>/KetQua';
}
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
 out=out.replace(/'?(?<![\w.])\/[^'"\n]*?source_private\.(?:pdf|pending)'?/gi,name?'«'+name+'»':'file nguồn');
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
