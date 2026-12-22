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
  box.textContent = `⭐ Có bản mới ${check.latest_short_commit} trên nhánh ${check.branch || 'dev-2.0'}.`;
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
