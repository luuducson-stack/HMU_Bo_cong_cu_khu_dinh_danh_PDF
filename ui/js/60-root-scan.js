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
