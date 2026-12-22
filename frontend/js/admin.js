/* global apiFetch, getToken, clearToken, fetchCurrentSession, signOut */

'use strict';

const ADMIN_SIDEBAR_KEY = 'rc_admin_sidebar_collapsed';

const PAGE_TITLES = {
  dashboard:           'Dashboard',
  'users-roles':       'Users & Roles',
  'feature-flags':     'Voice & Feature Flags',
  'uat-audit':         'UAT & Satisfaction',
  settings:            'Settings',
};

const adminApp           = document.getElementById('adminApp');
const sidebar            = document.getElementById('sidebar');
const sidebarOverlay     = document.getElementById('sidebarOverlay');
const collapseSidebarBtn = document.getElementById('collapseSidebarBtn');
const mobileMenuBtn      = document.getElementById('mobileMenuBtn');
const topbarPageTitle    = document.getElementById('topbarPageTitle');
const adminLogoutBtn     = document.getElementById('adminLogoutBtn');

const navItems = Array.from(document.querySelectorAll('.nav-item[data-page]'));

const pageSections = {
  dashboard:           document.getElementById('view-admin-dashboard'),
  'users-roles':       document.getElementById('view-admin-users-roles'),
  'feature-flags':     document.getElementById('view-admin-feature-flags'),
  'uat-audit':         document.getElementById('view-admin-uat-audit'),
  settings:            document.getElementById('view-admin-settings'),
};

let currentAdmin = null;
let usersRoleFilter = 'all';
let usersSearchTimer = null;
const loaded = {};

function formatDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

function formatDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

function formatUptime(sec) {
  const s = Math.max(0, Number(sec || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  if (h > 0) return `${h}h ${m}m ${rem}s`;
  if (m > 0) return `${m}m ${rem}s`;
  return `${rem}s`;
}

function getInitials(name, email) {
  const src = (name || email || 'A').trim();
  const parts = src.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return src.slice(0, 2).toUpperCase();
}

function resumeBadge(status) {
  const map = {
    parsed:     ['badge-ok',   'Parsed'],
    failed:     ['badge-err',  'Failed'],
    processing: ['badge-warn', 'Processing'],
    uploaded:   ['badge-warn', 'Uploaded'],
  };
  const [cls, label] = map[status] || ['badge-muted', status || 'Unknown'];
  return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
}

function roleBadge(role) {
  if (role === 'admin') return '<span class="badge badge-admin">admin</span>';
  if (role === 'hr_manager') return '<span class="badge badge-ok">hr_manager</span>';
  return '<span class="badge badge-muted">candidate</span>';
}

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function setMsg(id, text, isError = false) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = text || '';
  el.className = text ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
}

// ── Sidebar & Navigation ────────────────────────────────────────────────────
function applySidebarState() {
  const collapsed = localStorage.getItem(ADMIN_SIDEBAR_KEY) === 'true';
  adminApp?.classList.toggle('sidebar-collapsed', collapsed);
}

collapseSidebarBtn?.addEventListener('click', () => {
  const next = !adminApp?.classList.contains('sidebar-collapsed');
  adminApp?.classList.toggle('sidebar-collapsed', next);
  localStorage.setItem(ADMIN_SIDEBAR_KEY, String(next));
});

function closeMobileMenu() {
  sidebar?.classList.remove('mobile-open');
  sidebarOverlay?.classList.remove('open');
}

mobileMenuBtn?.addEventListener('click', () => {
  const willOpen = !sidebar?.classList.contains('mobile-open');
  sidebar?.classList.toggle('mobile-open', willOpen);
  sidebarOverlay?.classList.toggle('open', willOpen);
});

sidebarOverlay?.addEventListener('click', closeMobileMenu);

function resolveAdminPage(page) {
  if (page === 'parser-logs' || page === 'deployment-health') return 'dashboard';
  return pageSections[page] ? page : 'dashboard';
}

function navigateTo(page) {
  const target = resolveAdminPage(page);
  Object.entries(pageSections).forEach(([key, el]) => {
    if (el) el.hidden = key !== target;
  });

  navItems.forEach(btn => {
    btn.classList.toggle('active', btn.dataset.page === target);
  });

  if (topbarPageTitle) topbarPageTitle.textContent = PAGE_TITLES[target] || 'Dashboard';

  if (window.location.hash !== `#${target}`) {
    history.replaceState(null, '', `#${target}`);
  }

  closeMobileMenu();
  loadPageData(target);
}

navItems.forEach(btn => {
  btn.addEventListener('click', () => navigateTo(btn.dataset.page));
});

window.addEventListener('hashchange', () => {
  navigateTo(resolveAdminPage(window.location.hash.replace('#', '')));
});

function loadPageData(page) {
  if (page === 'dashboard') {
    loaded.dashboard = true;
    loadOverview();
  } else if (page === 'users-roles') {
    loadUsersRoles();
  } else if (page === 'feature-flags') {
    loadFeatureFlags();
  } else if (page === 'uat-audit') {
    loadUatAudit();
  }
}

// ── 1. SYSTEM OVERVIEW DASHBOARD ─────────────────────────────────────────────
async function loadOverview() {
  const ts = Date.now();
  const noCacheOpts = { cache: 'no-store' };

  try {
    const [usersData, parserData, flagsData, uatData, healthData] = await Promise.all([
      apiFetch(`/api/admin/users?t=${ts}`, noCacheOpts),
      apiFetch(`/api/admin/parser-logs?t=${ts}`, noCacheOpts),
      apiFetch(`/api/admin/feature-flags?t=${ts}`, noCacheOpts),
      apiFetch(`/api/admin/uat-audit?t=${ts}`, noCacheOpts),
      apiFetch(`/api/admin/health?t=${ts}`, noCacheOpts),
    ]);

    const counts = usersData.counts || {};
    const totalUsers = counts.total ?? (usersData.users || []).length;
    const adminsCnt = counts.admin ?? 0;
    const hrCnt = counts.hr_manager ?? 0;
    const candCnt = counts.candidate ?? 0;
    setText('statTotalUsers', String(totalUsers));
    setText('statUsersByRoleSub', `${adminsCnt} Admin · ${hrCnt} HR · ${candCnt} Candidate`);

    const pSum = parserData.summary || {};
    const pRate = pSum.success_rate_pct ?? 100;
    setText('statParserSuccessRate', `${Number(pRate).toFixed(1)}%`);
    setText('statTotalResumesSub', `${pSum.parsed_count ?? 0} parsed / ${pSum.total_jobs ?? 0} total`);

    const flags = flagsData.flags || {};
    const activeFlagsCount = ['voice_screening_enabled', 'whisper_local_enabled'].filter(k => Boolean(flags[k])).length;
    setText('statActiveFlags', `${activeFlagsCount} / 2`);
    setText('statVoiceFlagSub', flags.voice_screening_enabled ? 'Voice Screening: Enabled' : 'Voice Screening: Disabled');

    const fbCnt = Number(uatData.total_responses ?? 0);
    const satPct = Number(uatData.satisfaction_pct ?? 0);
    setText('statUatScore', fbCnt ? `${satPct.toFixed(1)}%` : '—');
    setText('statUatSub', fbCnt ? (satPct >= 85 ? `PASS ≥85% (${fbCnt} votes)` : `Below 85% (${fbCnt} votes)`) : 'No UAT ratings yet');

    const dbLat = healthData.database?.latency_ms;
    setText('statServiceHealth', healthData.status || 'Healthy');
    setText('statServiceHealthSub', dbLat !== null && dbLat !== undefined ? `DB ${dbLat} ms · ${healthData.embedding_backend || 'ready'}` : (healthData.embedding_backend || 'ready'));

    renderRecentAccounts(usersData.users || []);
    renderRecentResumeTimeline((parserData.logs || []).slice(0, 8));
  } catch (err) {
    console.error('Overview load failed:', err);
  }
}

function renderRecentAccounts(list) {
  const tbody = document.getElementById('recentAccountsTbody');
  if (!tbody) return;
  const recent = (list || []).slice(0, 8);
  if (!recent.length) {
    tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;padding:28px;color:var(--text-muted)">No accounts found.</td></tr>`;
    return;
  }
  tbody.innerHTML = recent.map(u => {
    const displayName = u.name || u.full_name || '—';
    const createdStr = formatDate(u.created_at);
    const activeStr = formatDate(u.last_active || u.created_at);
    return `
      <tr>
        <td><strong>${escapeHtml(displayName)}</strong></td>
        <td style="font-size:13px;color:var(--text-muted)">${escapeHtml(u.email)}</td>
        <td>${roleBadge(u.role)}</td>
        <td style="font-size:12px;color:var(--text-muted);white-space:nowrap">${escapeHtml(createdStr)} · ${escapeHtml(activeStr)}</td>
      </tr>
    `;
  }).join('');
}

function renderRecentResumeTimeline(list) {
  const container = document.getElementById('recentResumesTimeline');
  if (!container) return;
  if (!list.length) {
    container.innerHTML = `<div class="empty-state" style="padding:24px"><p style="margin:0">No parser activity recorded yet.</p></div>`;
    return;
  }
  container.innerHTML = list.map(r => `
    <div class="activity-item">
      <div style="min-width:0">
        <strong style="display:block;font-size:13.5px">${escapeHtml(r.candidate_name || 'Candidate')}</strong>
        <div style="font-size:12.5px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(r.file_name || '—')}</div>
      </div>
      <div style="display:flex;align-items:center;gap:10px;flex-shrink:0">
        <span>${formatDateTime(r.created_at || r.uploaded_at)}</span>
        ${resumeBadge(r.upload_status || r.status)}
      </div>
    </div>
  `).join('');
}

// ── 2. USERS & ROLES ─────────────────────────────────────────────────────────
let pendingDeleteUser = null;
const deleteUserModal       = document.getElementById('deleteUserModal');
const deleteUserCloseBtn    = document.getElementById('deleteUserCloseBtn');
const deleteUserConfirmText = document.getElementById('deleteUserConfirmText');
const deleteUserErrorMsg    = document.getElementById('deleteUserErrorMsg');
const cancelDeleteUserBtn   = document.getElementById('cancelDeleteUserBtn');
const confirmDeleteUserBtn  = document.getElementById('confirmDeleteUserBtn');

function closeDeleteUserModal() {
  if (deleteUserModal) deleteUserModal.hidden = true;
  pendingDeleteUser = null;
}

deleteUserCloseBtn?.addEventListener('click', closeDeleteUserModal);
cancelDeleteUserBtn?.addEventListener('click', closeDeleteUserModal);
deleteUserModal?.addEventListener('click', (e) => {
  if (e.target === deleteUserModal) closeDeleteUserModal();
});

confirmDeleteUserBtn?.addEventListener('click', async () => {
  if (!pendingDeleteUser) return;
  confirmDeleteUserBtn.disabled = true;
  confirmDeleteUserBtn.textContent = 'Deleting…';
  if (deleteUserErrorMsg) { deleteUserErrorMsg.textContent = ''; deleteUserErrorMsg.hidden = true; }
  try {
    await apiFetch(`/api/admin/users/${encodeURIComponent(pendingDeleteUser.id)}`, { method: 'DELETE' });
    setMsg('usersStatusMsg', `Deleted account "${pendingDeleteUser.email}".`);
    closeDeleteUserModal();
    loadOverview();
    loadUsersRoles();
  } catch (err) {
    if (deleteUserErrorMsg) {
      deleteUserErrorMsg.textContent = err.message || 'Delete failed.';
      deleteUserErrorMsg.hidden = false;
    }
    confirmDeleteUserBtn.disabled = false;
    confirmDeleteUserBtn.textContent = 'Delete Account';
  }
});

async function loadUsersRoles() {
  const tbody = document.getElementById('usersTableTbody');
  if (!tbody) return;
  tbody.innerHTML = `<tr><td colspan="6"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;
  const q = (document.getElementById('usersSearchInput')?.value || '').trim();
  const roleSelectVal = document.getElementById('usersRoleSelect')?.value || usersRoleFilter || 'all';
  usersRoleFilter = roleSelectVal;
  try {
    const params = new URLSearchParams({ role: usersRoleFilter });
    if (q) params.set('q', q);
    const data = await apiFetch(`/api/admin/users?${params.toString()}`);
    const users = data.users || [];
    const counts = data.counts || {};
    setText('usersTotalBadge', `${counts.total ?? users.length} accounts`);

    if (!users.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted)">No accounts match the selected filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = users.map(u => {
      const displayName = u.name || u.full_name || '—';
      const emailLower = String(u.email || '').toLowerCase();
      const isSelfOrPrimary = (
        (currentAdmin && String(u.id) === String(currentAdmin.id)) ||
        emailLower === 'admin@resume.com'
      );
      const isDeleteProtected = isSelfOrPrimary || emailLower === 'hr@resume.com';
      const isActive = u.is_active !== false;
      const createdStr = formatDate(u.created_at);
      const activeStr = formatDate(u.last_active || u.created_at);

      return `
        <tr data-user-row="${escapeHtml(u.id)}">
          <td><strong>${escapeHtml(displayName)}</strong></td>
          <td style="font-size:13px;color:var(--text-muted)">${escapeHtml(u.email)}</td>
          <td>
            <div style="display:inline-flex;align-items:center;gap:6px">
              <select class="user-role-select" data-user-role="${escapeHtml(u.id)}" ${isSelfOrPrimary ? 'disabled' : ''} style="padding:5px 8px;border:1px solid #CBD5E1;border-radius:6px;font-size:12.5px">
                <option value="candidate" ${u.role === 'candidate' ? 'selected' : ''}>candidate</option>
                <option value="hr_manager" ${u.role === 'hr_manager' ? 'selected' : ''}>hr_manager</option>
                <option value="admin" ${u.role === 'admin' ? 'selected' : ''}>admin</option>
              </select>
            </div>
          </td>
          <td><span class="badge ${isActive ? 'badge-ok' : 'badge-err'}">${isActive ? 'Active' : 'Inactive'}</span></td>
          <td style="font-size:12px;color:var(--text-muted);white-space:nowrap">${escapeHtml(createdStr)} / ${escapeHtml(activeStr)}</td>
          <td style="text-align:right">
            <div class="action-group" style="justify-content:flex-end">
              ${isSelfOrPrimary
                ? '<span class="badge badge-muted">Active Admin</span>'
                : `<button type="button" class="btn-secondary btn-sm" data-reset-role="${escapeHtml(u.id)}">Reset Role</button>
                   <button type="button" class="btn-secondary btn-sm" data-toggle-active="${escapeHtml(u.id)}" data-next-active="${isActive ? 'false' : 'true'}">${isActive ? 'Deactivate' : 'Activate'}</button>`}
              ${isDeleteProtected
                ? ''
                : `<button type="button" class="btn-delete" data-delete-user="${escapeHtml(u.id)}" data-delete-name="${escapeHtml(displayName)}" data-delete-email="${escapeHtml(u.email)}">Delete</button>`}
            </div>
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('button[data-reset-role]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const uid = btn.dataset.resetRole;
        const roleVal = tbody.querySelector(`select[data-user-role="${CSS.escape(uid)}"]`)?.value;
        btn.disabled = true;
        btn.textContent = 'Saving…';
        try {
          await apiFetch(`/api/admin/users/${encodeURIComponent(uid)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ role: roleVal }),
          });
          setMsg('usersStatusMsg', `Updated role to "${roleVal}".`);
          loadOverview();
          loadUsersRoles();
        } catch (err) {
          setMsg('usersStatusMsg', err.message || 'Role update failed.', true);
          btn.disabled = false;
          btn.textContent = 'Reset Role';
        }
      });
    });

    tbody.querySelectorAll('button[data-toggle-active]').forEach(btn => {
      btn.addEventListener('click', async () => {
        const uid = btn.dataset.toggleActive;
        const nextActive = btn.dataset.nextActive === 'true';
        btn.disabled = true;
        try {
          await apiFetch(`/api/admin/users/${encodeURIComponent(uid)}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ is_active: nextActive }),
          });
          setMsg('usersStatusMsg', `Account ${nextActive ? 'activated' : 'deactivated'} cleanly.`);
          loadOverview();
          loadUsersRoles();
        } catch (err) {
          setMsg('usersStatusMsg', err.message || 'Status toggle failed.', true);
          btn.disabled = false;
        }
      });
    });

    tbody.querySelectorAll('button[data-delete-user]').forEach(btn => {
      btn.addEventListener('click', () => {
        pendingDeleteUser = {
          id: btn.dataset.deleteUser,
          name: btn.dataset.deleteName,
          email: btn.dataset.deleteEmail,
        };
        if (deleteUserConfirmText) {
          deleteUserConfirmText.textContent = `Are you sure you want to permanently delete ${pendingDeleteUser.name} (${pendingDeleteUser.email})? This action cannot be undone.`;
        }
        if (deleteUserErrorMsg) { deleteUserErrorMsg.textContent = ''; deleteUserErrorMsg.hidden = true; }
        if (confirmDeleteUserBtn) {
          confirmDeleteUserBtn.disabled = false;
          confirmDeleteUserBtn.textContent = 'Delete Account';
        }
        if (deleteUserModal) deleteUserModal.hidden = false;
      });
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load users: ${escapeHtml(err.message)}</td></tr>`;
  }
}

document.getElementById('usersRoleSelect')?.addEventListener('change', (e) => {
  usersRoleFilter = e.target.value || 'all';
  loadUsersRoles();
});
document.getElementById('usersSearchInput')?.addEventListener('input', () => {
  clearTimeout(usersSearchTimer);
  usersSearchTimer = setTimeout(loadUsersRoles, 220);
});
document.getElementById('refreshUsersBtn')?.addEventListener('click', loadUsersRoles);

// ── 4. VOICE & FEATURE FLAGS ─────────────────────────────────────────────────
function renderFeatureFlagsUi(data) {
  const f = data?.flags || {};
  const sh = data?.speech_health || {};

  const voiceEl = document.getElementById('flagVoiceEnabled');
  const whisperEl = document.getElementById('flagWhisperLocal');
  const limitEl = document.getElementById('flagAudioLimitMb');
  const retEl = document.getElementById('flagRetentionDays');

  if (voiceEl) voiceEl.checked = Boolean(f.voice_screening_enabled);
  if (whisperEl) whisperEl.checked = Boolean(f.whisper_local_enabled);
  if (limitEl) limitEl.value = String(f.audio_storage_limit_mb ?? 15);
  if (retEl) retEl.value = String(f.audio_retention_days ?? 30);

  const badge = document.getElementById('speechHealthBadge');
  if (badge) {
    const st = sh.status || 'Ready';
    badge.textContent = `Speech Service: ${st}`;
    badge.className = `badge ${st === 'Ready' ? 'badge-ok' : (st === 'Disabled' ? 'badge-err' : 'badge-warn')}`;
  }

  setText('speechDiagStatus', sh.status || '—');
  setText('speechDiagMode', sh.active_mode || '—');
  setText('speechDiagWhisper', sh.whisper_installed ? 'Installed' : 'Not Installed');
  setText('speechDiagSr', sh.speech_recognition_installed ? 'Installed' : 'Not Installed');
  setText('speechDiagSoundfile', sh.soundfile_installed ? 'Installed' : 'Not Installed');
  setText('speechDiagOpenAi', sh.openai_api_configured ? 'Configured' : 'Not Configured');
}

async function loadFeatureFlags() {
  try {
    const data = await apiFetch('/api/admin/feature-flags');
    renderFeatureFlagsUi(data);
  } catch (err) {
    setMsg('flagsStatusMsg', err.message || 'Failed to load feature flags.', true);
  }
}

document.getElementById('reloadFlagsBtn')?.addEventListener('click', loadFeatureFlags);
document.getElementById('saveFlagsBtn')?.addEventListener('click', async () => {
  const btn = document.getElementById('saveFlagsBtn');
  btn.disabled = true;
  try {
    const payload = {
      voice_screening_enabled: Boolean(document.getElementById('flagVoiceEnabled')?.checked),
      whisper_local_enabled: Boolean(document.getElementById('flagWhisperLocal')?.checked),
      audio_storage_limit_mb: Number(document.getElementById('flagAudioLimitMb')?.value || 15),
      audio_retention_days: Number(document.getElementById('flagRetentionDays')?.value || 30),
    };
    const data = await apiFetch('/api/admin/feature-flags', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    renderFeatureFlagsUi(data);
    setMsg('flagsStatusMsg', 'Feature flags persisted cleanly.');
    loadOverview();
  } catch (err) {
    setMsg('flagsStatusMsg', err.message || 'Failed to save feature flags.', true);
  } finally {
    btn.disabled = false;
  }
});

// ── 5. UAT & SATISFACTION AUDIT + CSV EXPORT ─────────────────────────────────
async function loadUatAudit() {
  const tbody = document.getElementById('uatAuditTbody');
  if (tbody) tbody.innerHTML = `<tr><td colspan="6"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;
  try {
    const data = await apiFetch('/api/admin/uat-audit');
    const pct = Number(data.satisfaction_pct || 0);
    const total = Number(data.total_responses || 0);
    const avg = Number(data.avg_rating || 0);
    const met = Boolean(data.target_met);

    setText('uatAuditPct', `${pct.toFixed(1)}%`);
    setText('uatAuditAvg', `${avg.toFixed(2)} / 5`);
    setText('uatAuditTotal', String(total));

    const fill = document.getElementById('uatAuditFill');
    if (fill) {
      fill.style.width = `${Math.min(100, Math.max(0, pct))}%`;
      fill.style.background = met ? '#16A34A' : (pct >= 70 ? '#2563EB' : '#D97706');
    }

    const badge = document.getElementById('uatTargetBadge');
    if (badge) {
      badge.textContent = total ? (met ? `PASS (${pct.toFixed(1)}% ≥ 85%)` : `BELOW TARGET (${pct.toFixed(1)}% / 85%)`) : 'NO RATINGS YET';
    }

    const rows = data.entries || [];
    if (tbody) {
      tbody.innerHTML = rows.length
        ? rows.map(r => `
          <tr>
            <td style="font-size:12px;color:var(--text-muted);white-space:nowrap">${formatDateTime(r.created_at)}</td>
            <td><strong>${escapeHtml(r.user_email || '—')}</strong></td>
            <td>${roleBadge(r.user_role || 'hr_manager')}</td>
            <td>${escapeHtml(r.module || 'Overall Platform')}</td>
            <td class="mono"><strong>${r.rating} / 5</strong> (${'★'.repeat(Number(r.rating || 0))})</td>
            <td style="font-size:13px;color:var(--text-secondary)">${escapeHtml(r.comment || '—')}</td>
          </tr>
        `).join('')
        : `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted)">No UAT ratings submitted yet. Ratings submitted from HR Manager Feedback/UAT appear here automatically.</td></tr>`;
    }
  } catch (err) {
    if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load UAT audit: ${escapeHtml(err.message)}</td></tr>`;
  }
}

document.getElementById('refreshUatAuditBtn')?.addEventListener('click', loadUatAudit);
document.getElementById('exportUatCsvBtn')?.addEventListener('click', async () => {
  try {
    const resp = await fetch('/api/admin/uat-audit/export', {
      headers: { Authorization: `Bearer ${getToken()}` },
    });
    if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
    const csvText = await resp.text();
    const blob = new Blob([csvText], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'uat-satisfaction-audit.csv';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (err) {
    console.error('CSV export failed:', err);
  }
});

// ── LOGOUT & BOOTSTRAP ───────────────────────────────────────────────────────
adminLogoutBtn?.addEventListener('click', () => signOut());
document.getElementById('topbarSignOutBtn')?.addEventListener('click', () => signOut());

async function bootstrap() {
  if (!getToken()) {
    window.location.replace('login.html');
    return;
  }

  let session;
  try {
    session = await fetchCurrentSession();
  } catch {
    window.location.replace('login.html');
    return;
  }

  if (!session || !session.user || session.user.role !== 'admin') {
    clearToken();
    window.location.replace('login.html');
    return;
  }

  const user = session.user;
  currentAdmin = user;

  setText('sidebarAvatar', 'A');
  setText('sidebarAdminName', 'Administrator');
  setText('settingsName', user.full_name || '—');
  setText('settingsEmail', user.email);
  setText('settingsSince', formatDate(user.created_at));

  if (adminApp) adminApp.hidden = false;
  applySidebarState();

  const hash = window.location.hash.replace('#', '');
  navigateTo(resolveAdminPage(hash));
}

bootstrap();
