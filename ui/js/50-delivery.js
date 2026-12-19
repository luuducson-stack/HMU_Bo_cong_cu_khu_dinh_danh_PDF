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
