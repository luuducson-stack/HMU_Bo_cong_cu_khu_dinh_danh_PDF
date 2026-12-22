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
  $('batchStatus').textContent='Mất kết nối máy chủ ('+e.message+'). Hãy bật lại '+launcherName();
  const wasOffline=serverOffline;
  showOfflineModal('Mất kết nối máy chủ ('+e.message+'). Hãy bật lại '+launcherName());
  if(!wasOffline){
   notify('Mất kết nối tới máy chủ HMU! Vui lòng bật lại '+launcherName()+' để tiếp tục.','err');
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
