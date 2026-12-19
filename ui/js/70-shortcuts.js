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

