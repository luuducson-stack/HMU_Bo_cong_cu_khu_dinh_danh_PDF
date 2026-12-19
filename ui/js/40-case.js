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
