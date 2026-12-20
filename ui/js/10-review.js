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
// Page images of the open file, prefetched into tab memory only (the server still answers no-store).
// Key = job_id|page, taken when the request starts; a different job drops every entry and ignores late replies.
// revision is deliberately not in the key: /page/N serves pages/N.png verbatim and that file is written once, in prepare, under a fresh job_id; review edits never change it.
const PAGE_IMAGE_MAX=6,pageImageCache=new Map(),pageImageLoading=new Set();
let pageImageOwner='',pageImageShown='';
const pageImageUrl=n=>'/page/'+n+'?job_id='+encodeURIComponent(data.job_id);
const pageImageOwnerNow=()=>data.job_id;
function pageImageSync(){
 if(pageImageOwnerNow()===pageImageOwner)return;
 pageImageCache.forEach(u=>URL.revokeObjectURL(u));
 pageImageCache.clear();pageImageLoading.clear();pageImageShown='';
 pageImageOwner=pageImageOwnerNow();
}
function pageImageStore(key,blob){
 pageImageCache.set(key,URL.createObjectURL(blob));
 while(pageImageCache.size>PAGE_IMAGE_MAX){
  const old=[...pageImageCache.keys()].find(k=>k!==pageImageShown); // never revoke the image on screen
  if(!old)break;
  URL.revokeObjectURL(pageImageCache.get(old));pageImageCache.delete(old);
 }
}
function prefetchAround(n){
 if(previewOutput||typeof URL==='undefined'||!URL.createObjectURL)return;
 const owner=pageImageOwner;
 [n-1,n+1,n+2].forEach(p=>{
  const key=owner+'|'+p;
  if(p<1||p>data.pages.length||pageImageCache.has(key)||pageImageLoading.has(key))return;
  pageImageLoading.add(key);
  fetch(pageImageUrl(p)).then(r=>{if(!r.ok)throw Error('prefetch '+r.status);return r.blob()})
   .then(b=>{if(data&&pageImageOwner===owner&&pageImageOwnerNow()===owner&&!pageImageCache.has(key))pageImageStore(key,b)})
   .catch(()=>{}) // silent: show() falls back to the plain page URL
   .finally(()=>pageImageLoading.delete(key));
 });
}
function show(){if(!data)return;files=files.map(f=>f.job_id===data.job_id?{...f,reviewed:data.pages.filter(p=>p.reviewed).length}:f);const picker=$('caseFile');picker.replaceChildren();files.forEach(f=>{const o=document.createElement('option');o.value=f.index;o.textContent=caseFileLabel(f);o.selected=f.job_id===data.job_id;picker.append(o)});picker.classList.toggle('hide',!files.length);$('caseScope').classList.toggle('hide',!files.length);$('uploadInputs').classList.toggle('hide',!queueId);updateWorkspace();$('pageNo').value=pn+1;$('pageNo').max=data.pages.length;$('pageTotal').textContent='/ '+data.pages.length;$('note').value=page().note||'';img.onload=draw;img.onerror=()=>status('Không mở được ảnh PDF; có thể cần xuất và kiểm lại sau khi sửa vùng khử',true);pageImageSync();let src=previewOutput&&queueId?'/batch/preview?queue_id='+queueId+'&revision='+data.revision+'&page='+(pn+1):pageImageUrl(pn+1);pageImageShown='';if(!previewOutput){pageImageShown=pageImageOwner+'|'+(pn+1);const hit=pageImageCache.get(pageImageShown);if(hit){pageImageCache.delete(pageImageShown);pageImageCache.set(pageImageShown,hit);src=hit}}img.src=src;if(!previewOutput)prefetchAround(pn+1);$('compareOutput').textContent=previewOutput?'Xem ảnh nguồn':'Xem PDF đã khử';renderIssues();list();status('Đã duyệt '+data.pages.filter(p=>p.reviewed).length+'/'+data.pages.length+' trang · Trang '+(pn+1)+(page().reviewed?' đã duyệt':' chưa duyệt')+' · OCR: '+(data.ocr_pages_count||0)+' trang · Watermark bóc riêng: '+data.watermarks_removed.length)}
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
