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
