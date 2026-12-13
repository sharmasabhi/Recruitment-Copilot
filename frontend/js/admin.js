/* global apiFetch, getToken, clearToken, fetchCurrentSession, signOut */

'use strict';

const ADMIN_SIDEBAR_KEY = 'rc_admin_sidebar_collapsed';

const PAGE_TITLES = {
  dashboard:  'Dashboard',
  matching:   'AI Candidate Matching & Skill Gap',
  interview:  'AI Interview & Evaluation Engine',
  ats:        'ATS Candidate Synchronization & Pipeline',
  candidates: 'Candidates',
  resumes:    'Resume Screening',
  settings:   'Settings',
};

const adminApp        = document.getElementById('adminApp');
const sidebar         = document.getElementById('sidebar');
const sidebarOverlay  = document.getElementById('sidebarOverlay');
const collapseSidebarBtn = document.getElementById('collapseSidebarBtn');
const mobileMenuBtn   = document.getElementById('mobileMenuBtn');
const topbarPageTitle = document.getElementById('topbarPageTitle');
const adminLogoutBtn  = document.getElementById('adminLogoutBtn');

const navItems = Array.from(document.querySelectorAll('.nav-item[data-page]'));

const pageSections = {
  dashboard:  document.getElementById('view-admin-dashboard'),
  matching:   document.getElementById('view-admin-matching'),
  interview:  document.getElementById('view-admin-interview'),
  ats:        document.getElementById('view-admin-ats'),
  candidates: document.getElementById('view-admin-candidates'),
  resumes:    document.getElementById('view-admin-resumes'),
  settings:   document.getElementById('view-admin-settings'),
};

const candidateModal = document.getElementById('candidateModal');
const modalCloseBtn  = document.getElementById('modalCloseBtn');
const modalBody      = document.getElementById('modalBody');
const modalTitle     = document.getElementById('modalTitle');

const skillGapModal         = document.getElementById('skillGapModal');
const skillGapModalCloseBtn = document.getElementById('skillGapModalCloseBtn');
const skillGapModalBody     = document.getElementById('skillGapModalBody');
const skillGapModalTitle    = document.getElementById('skillGapModalTitle');

const deleteConfirmModal  = document.getElementById('deleteConfirmModal');
const deleteModalTitle    = document.getElementById('deleteModalTitle');
const deleteModalCloseBtn = document.getElementById('deleteModalCloseBtn');
const deleteConfirmText   = document.getElementById('deleteConfirmText');
const deleteErrorMsg      = document.getElementById('deleteErrorMsg');
const cancelDeleteBtn     = document.getElementById('cancelDeleteBtn');
const confirmDeleteBtn    = document.getElementById('confirmDeleteBtn');

let currentAdmin = null;
let searchTimer  = null;
let latestMatchPayload = null;
let selectedJdFile = null;
let allCandidatesCache = [];
let activeSkillFilter = '';
let pendingDeleteTarget = null;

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

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getInitials(name, email) {
  const src = (name || email || 'A').trim();
  const parts = src.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return src.slice(0, 2).toUpperCase();
}

function resumeBadge(status) {
  const map = {
    parsed:     ['badge-ok',    'Parsed'],
    failed:     ['badge-err',   'Failed'],
    processing: ['badge-warn',  'Processing'],
    uploaded:   ['badge-warn',  'Uploaded'],
    pending:    ['badge-warn',  'Pending'],
  };
  const [cls, label] = map[status] || ['badge-muted', status === 'not_uploaded' ? 'No Resume' : (status || 'No Resume')];
  return `<span class="badge ${cls}">${label}</span>`;
}

function profileStatusBadge(completion) {
  const pctVal = completion || 0;
  if (pctVal >= 80) return `<span class="badge badge-ok">Completed</span>`;
  if (pctVal > 10)  return `<span class="badge badge-warn">In Progress</span>`;
  return `<span class="badge badge-muted">Starter</span>`;
}

function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function pct(num, den) {
  if (!den || den === 0) return '—';
  return `${Math.round((num / den) * 100)}%`;
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

// ── Sidebar & Navigation ────────────────────────────────────────────────────
function applySidebarState() {
  const collapsed = localStorage.getItem(ADMIN_SIDEBAR_KEY) === 'true';
  adminApp.classList.toggle('sidebar-collapsed', collapsed);
}

collapseSidebarBtn.addEventListener('click', () => {
  const next = !adminApp.classList.contains('sidebar-collapsed');
  adminApp.classList.toggle('sidebar-collapsed', next);
  localStorage.setItem(ADMIN_SIDEBAR_KEY, String(next));
});

function closeMobileMenu() {
  sidebar.classList.remove('mobile-open');
  sidebarOverlay.classList.remove('open');
}

mobileMenuBtn.addEventListener('click', () => {
  const willOpen = !sidebar.classList.contains('mobile-open');
  sidebar.classList.toggle('mobile-open', willOpen);
  sidebarOverlay.classList.toggle('open', willOpen);
});

sidebarOverlay.addEventListener('click', closeMobileMenu);

const loaded = {};

function navigateTo(page) {
  const target = pageSections[page] ? page : 'dashboard';
  Object.entries(pageSections).forEach(([key, el]) => {
    el.hidden = key !== target;
  });

  navItems.forEach(btn => {
    btn.classList.toggle('active', btn.dataset.page === target);
  });

  topbarPageTitle.textContent = PAGE_TITLES[target] || 'Dashboard';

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
  const page = window.location.hash.replace('#', '');
  navigateTo(pageSections[page] ? page : 'dashboard');
});

const goToMatchingBtn = document.getElementById('goToMatchingBtn');
if (goToMatchingBtn) {
  goToMatchingBtn.addEventListener('click', () => navigateTo('matching'));
}

function loadPageData(page) {
  if (page === 'dashboard' && !loaded.dashboard) {
    loaded.dashboard = true;
    loadOverview();
  }
  if (page === 'candidates' && !loaded.candidates) {
    loaded.candidates = true;
    loadCandidates(document.getElementById('candidateSearchInput')?.value.trim() || '');
  }
  if (page === 'resumes' && !loaded.resumes) {
    loaded.resumes = true;
    loadResumes();
  }
  if (page === 'interview' && window.loadAdminInterviewTab) {
    window.loadAdminInterviewTab();
  }
  if (page === 'ats' && window.loadAdminAtsTab) {
    window.loadAdminAtsTab();
  }
}

// ── OVERVIEW ─────────────────────────────────────────────────────────────────
async function loadOverview() {
  try {
    const data = await apiFetch('/api/admin/overview');
    const stats = data.stats || data;

    setText('statTotalCandidates', stats.total_candidates ?? '0');
    setText('statParsedResumes', stats.parsed_resumes ?? '0');
    setText('statTotalResumesSub', `${stats.total_resumes ?? 0} total uploaded`);
    setText('statAvgMatchScore', stats.avg_match_score !== null && stats.avg_match_score !== undefined ? `${stats.avg_match_score}%` : '—');
    setText('statActiveJds', String(stats.active_job_descriptions ?? 0));

    renderRecentCandidates(data.recent_candidates || []);
    renderRecentResumeTimeline(data.recent_resume_activity || []);
  } catch (err) {
    console.error('Overview load failed:', err);
  }
}

function renderRecentCandidates(list) {
  const tbody = document.getElementById('recentCandidatesTbody');
  if (!list.length) {
    tbody.innerHTML = `<tr><td colspan="4" style="text-align:center;padding:28px;color:var(--text-muted)">No candidates registered yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = list.map(c => {
    const initials = getInitials(c.full_name, c.email);
    const skillChips = (c.skills || []).slice(0, 3).map(sk => `<span class="chip" style="padding:2px 8px;font-size:11px">${escapeHtml(sk)}</span>`).join('');
    const extraCount = (c.skills || []).length > 3 ? `<span class="score-pill" style="margin:0">+${c.skills.length - 3}</span>` : '';
    return `
      <tr>
        <td>
          <div style="display:flex;align-items:center;gap:10px">
            <div class="avatar" style="width:32px;height:32px;font-size:11.5px">${escapeHtml(initials)}</div>
            <div>
              <strong>${escapeHtml(c.full_name || '—')}</strong>
              <div style="font-size:12px;color:var(--text-muted)">${escapeHtml(c.email)}</div>
            </div>
          </div>
        </td>
        <td>
          <div class="chip-group" style="margin:0;gap:4px">
            ${skillChips || `<span style="color:var(--text-muted);font-size:12px">—</span>`}${extraCount}
          </div>
        </td>
        <td>${resumeBadge(c.resume_status)}</td>
        <td style="text-align:right">
          <button type="button" class="btn btn-sm btn-secondary" onclick="openCandidateModal('${escapeHtml(c.id)}')">Inspect Profile</button>
        </td>
      </tr>
    `;
  }).join('');
}

function renderRecentResumeTimeline(list) {
  const container = document.getElementById('recentResumesTimeline');
  if (!container) return;
  if (!list.length) {
    container.innerHTML = `<div class="empty-state" style="padding:24px"><p style="margin:0">No resume activity yet.</p></div>`;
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

// ── CANDIDATES DIRECTORY & SKILL FILTER PILLS ────────────────────────────────
function renderCandidateDirectory(list) {
  const tbody = document.getElementById('candidatesTbody');
  const countEl = document.getElementById('candidateCount');
  const filtered = activeSkillFilter
    ? list.filter(c => (c.skills || []).some(s => s.toLowerCase() === activeSkillFilter.toLowerCase()))
    : list;

  if (countEl) countEl.textContent = `${filtered.length} candidate${filtered.length !== 1 ? 's' : ''}`;

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:28px;color:var(--text-muted)">No candidates match the current filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered.map(c => {
    const initials = getInitials(c.full_name, c.email);
    const skillChips = (c.skills || []).slice(0, 4).map(s => `<span class="chip" style="padding:2px 8px;font-size:11px">${escapeHtml(s)}</span>`).join('');
    const more = (c.skills || []).length > 4 ? `<span class="score-pill" style="margin:0">+${c.skills.length - 4}</span>` : '';
    return `
      <tr data-candidate-id="${escapeHtml(c.id)}">
        <td>
          <div style="display:flex;align-items:center;gap:10px">
            <div class="avatar" style="width:34px;height:34px;font-size:12px">${escapeHtml(initials)}</div>
            <div>
              <strong>${escapeHtml(c.full_name || '—')}</strong>
              <div style="font-size:12px;color:var(--text-muted)">${escapeHtml(c.email)}</div>
            </div>
          </div>
        </td>
        <td><div class="chip-group" style="margin:0;gap:4px">${skillChips || `<span style="color:var(--text-muted);font-size:12px">—</span>`}${more}</div></td>
        <td>${resumeBadge(c.resume_status)}</td>
        <td>${profileStatusBadge(c.profile_completion)}</td>
        <td style="color:var(--text-muted);font-size:12.5px">${formatDate(c.created_at)}</td>
        <td style="text-align:right">
          <div class="action-group">
            <button type="button" class="btn btn-sm btn-secondary" onclick="openCandidateModal('${escapeHtml(c.id)}')">Inspect Profile</button>
            <button type="button" class="btn-delete" data-delete-id="${escapeHtml(c.id)}" data-delete-name="${escapeHtml(c.full_name || 'Candidate')}" data-delete-email="${escapeHtml(c.email || '')}">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>
              Delete
            </button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

function renderCandidateSkillFilterPills(list) {
  const wrap = document.getElementById('candidateSkillFilters');
  if (!wrap) return;
  const counts = {};
  list.forEach(c => {
    (c.skills || []).forEach(sk => {
      counts[sk] = (counts[sk] || 0) + 1;
    });
  });
  const topSkills = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([sk]) => sk);
  if (!topSkills.length) {
    wrap.innerHTML = '';
    return;
  }
  const pills = [`<button type="button" class="filter-pill ${activeSkillFilter === '' ? 'active' : ''}" data-skill="">All Skills</button>`]
    .concat(topSkills.map(sk => `<button type="button" class="filter-pill ${activeSkillFilter === sk ? 'active' : ''}" data-skill="${escapeHtml(sk)}">${escapeHtml(sk)}</button>`));
  wrap.innerHTML = pills.join('');
  wrap.querySelectorAll('.filter-pill').forEach(btn => {
    btn.addEventListener('click', () => {
      activeSkillFilter = btn.dataset.skill || '';
      renderCandidateSkillFilterPills(allCandidatesCache);
      renderCandidateDirectory(allCandidatesCache);
    });
  });
}

async function loadCandidates(query) {
  const tbody = document.getElementById('candidatesTbody');
  tbody.innerHTML = `<tr><td colspan="6"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;

  try {
    const qs = query ? `?q=${encodeURIComponent(query)}` : '';
    const data = await apiFetch(`/api/admin/candidates${qs}`);
    allCandidatesCache = Array.isArray(data) ? data : (data.candidates || []);
    renderCandidateSkillFilterPills(allCandidatesCache);
    renderCandidateDirectory(allCandidatesCache);
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load candidates.</td></tr>`;
    console.error(err);
  }
}

document.getElementById('candidateSearchInput')?.addEventListener('input', (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => loadCandidates(e.target.value.trim()), 300);
});

// ── CANDIDATE DETAIL MODAL (RELEVANT-ONLY SECTIONS) ──────────────────────────
async function openCandidateModal(candidateId) {
  candidateModal.hidden = false;
  modalTitle.textContent = 'Candidate Profile';
  modalBody.innerHTML = `<div class="skeleton" style="height:80px;margin-bottom:14px"></div><div class="skeleton" style="height:140px"></div>`;

  try {
    const d = await apiFetch(`/api/admin/candidates/${candidateId}`);
    renderCandidateModal(d);
  } catch (err) {
    modalBody.innerHTML = `<p style="color:var(--danger);text-align:center;padding:32px">Failed to load candidate: ${escapeHtml(err.message)}</p>`;
  }
}
window.openCandidateModal = openCandidateModal;

window.openCandidateProfileByIdOrEmail = async function openCandidateProfileByIdOrEmail(candidateId, email, name = 'Candidate') {
  if (candidateId) {
    return openCandidateModal(candidateId);
  }
  const cleanEmail = String(email || '').trim().toLowerCase();
  const cachedMatch = allCandidatesCache.find(c => cleanEmail && String(c.email || '').toLowerCase() === cleanEmail);
  if (cachedMatch?.id) {
    return openCandidateModal(cachedMatch.id);
  }
  if (cleanEmail) {
    try {
      const resp = await apiFetch(`/api/admin/candidates?q=${encodeURIComponent(cleanEmail)}`);
      const match = (resp.candidates || []).find(c => String(c.email || '').toLowerCase() === cleanEmail);
      if (match?.id) {
        return openCandidateModal(match.id);
      }
    } catch {
      // Fall through to helpful notice
    }
  }
  candidateModal.hidden = false;
  modalTitle.textContent = `${name} · Preview Profile`;
  modalBody.innerHTML = `<div class="empty-state" style="padding:28px"><p style="margin:0;color:#475569">No registered candidate profile exists for <strong>${escapeHtml(cleanEmail || name)}</strong> (simulator preview entry).</p></div>`;
};

function renderCandidateModal(d) {
  const p = d.profile || d;
  const full_name = d.full_name || p.full_name || '';
  const email     = d.email     || p.email     || '';
  const created_at = d.created_at || p.created_at;
  const initials = getInitials(full_name, email);

  const skillsList = d.skills || [];
  const eduList    = d.education || [];
  const expList    = d.work_experience || d.experience || [];
  const projList   = d.projects || [];
  const certList   = d.certifications || [];
  const resumeList = d.resume_history || d.resumes || [];
  const summary    = (p.summary || d.summary || '').trim();
  const expYears   = Number(d.experience_years || 0);

  const infoItems = [];
  if (p.phone) infoItems.push(`<div class="detail-info-item"><span>Phone</span><strong>${escapeHtml(p.phone)}</strong></div>`);
  if (p.location) infoItems.push(`<div class="detail-info-item"><span>Location</span><strong>${escapeHtml(p.location)}</strong></div>`);
  if (expYears > 0) infoItems.push(`<div class="detail-info-item"><span>Experience</span><strong class="mono">${escapeHtml(String(expYears))} yrs</strong></div>`);
  if (p.linkedin_url) infoItems.push(`<div class="detail-info-item"><span>LinkedIn</span><strong><a href="${escapeHtml(p.linkedin_url)}" target="_blank" rel="noopener">${escapeHtml(p.linkedin_url)}</a></strong></div>`);
  if (p.github_url) infoItems.push(`<div class="detail-info-item"><span>GitHub</span><strong><a href="${escapeHtml(p.github_url)}" target="_blank" rel="noopener">${escapeHtml(p.github_url)}</a></strong></div>`);
  if (p.portfolio_url) infoItems.push(`<div class="detail-info-item"><span>Portfolio</span><strong><a href="${escapeHtml(p.portfolio_url)}" target="_blank" rel="noopener">${escapeHtml(p.portfolio_url)}</a></strong></div>`);
  if (created_at) infoItems.push(`<div class="detail-info-item"><span>Registered</span><strong>${formatDate(created_at)}</strong></div>`);

  const sections = [];

  if (summary) {
    sections.push(`
      <div class="card" style="margin-top:14px">
        <div class="card-head"><h3>Professional Summary</h3></div>
        <p style="font-size:13.5px;color:var(--text-secondary);margin:0;white-space:pre-line">${escapeHtml(summary)}</p>
      </div>
    `);
  }

  if (skillsList.length) {
    sections.push(`
      <div class="card" style="margin-top:14px">
        <div class="card-head"><h3>Skills (${skillsList.length})</h3></div>
        <div class="chip-group">${skillsList.map(s => `<span class="chip">${escapeHtml(s.skill_name || s.name || s)}</span>`).join('')}</div>
      </div>
    `);
  }

  if (expList.length) {
    const expHtml = expList.map(e => {
      const dur = [e.start_date, e.end_date].filter(Boolean).join(' – ') || e.duration || '';
      return `
        <div class="entry-card">
          <strong>${escapeHtml(e.job_title || 'Role')}</strong>
          ${(e.company || dur) ? `<div class="entry-sub">${escapeHtml(e.company || '')}${e.company && dur ? ' · ' : ''}${escapeHtml(dur)}</div>` : ''}
          ${e.description ? `<div class="entry-desc">${escapeHtml(e.description)}</div>` : ''}
        </div>`;
    }).join('');
    sections.push(`<div class="card"><div class="card-head"><h3>Work Experience (${expList.length})</h3></div><div class="entries-list">${expHtml}</div></div>`);
  }

  if (eduList.length) {
    const eduHtml = eduList.map(e => {
      const sub = [e.institution, e.field_of_study, e.graduation_year ? String(e.graduation_year) : ''].filter(Boolean).join(' · ');
      return `
        <div class="entry-card">
          <strong>${escapeHtml(e.degree || 'Education')}</strong>
          ${sub ? `<div class="entry-sub">${escapeHtml(sub)}</div>` : ''}
          ${e.grade ? `<div class="entry-sub">${escapeHtml(e.grade)}</div>` : ''}
        </div>`;
    }).join('');
    sections.push(`<div class="card"><div class="card-head"><h3>Education (${eduList.length})</h3></div><div class="entries-list">${eduHtml}</div></div>`);
  }

  if (projList.length) {
    const projHtml = projList.map(pr => `
      <div class="entry-card">
        <strong>${escapeHtml(pr.project_name || pr.name || 'Project')}</strong>
        ${pr.technologies ? `<div class="entry-sub">${escapeHtml(pr.technologies)}</div>` : ''}
        ${pr.description ? `<div class="entry-desc">${escapeHtml(pr.description)}</div>` : ''}
        ${(pr.project_url || pr.url) ? `<a href="${escapeHtml(pr.project_url || pr.url)}" target="_blank" rel="noopener" style="font-size:13px">View →</a>` : ''}
      </div>`).join('');
    sections.push(`<div class="card"><div class="card-head"><h3>Projects (${projList.length})</h3></div><div class="entries-list">${projHtml}</div></div>`);
  }

  if (certList.length) {
    const certHtml = certList.map(c => {
      const sub = [c.issuing_organization, c.issue_date].filter(Boolean).join(' · ');
      return `
        <div class="entry-card">
          <strong>${escapeHtml(c.certification_name || c.name || 'Certification')}</strong>
          ${sub ? `<div class="entry-sub">${escapeHtml(sub)}</div>` : ''}
        </div>`;
    }).join('');
    sections.push(`<div class="card"><div class="card-head"><h3>Certifications (${certList.length})</h3></div><div class="entries-list">${certHtml}</div></div>`);
  }

  if (resumeList.length) {
    const resumeRows = resumeList.map(r => `
      <tr>
        <td style="font-size:13px">${escapeHtml(r.file_name || '—')}</td>
        <td style="font-size:12.5px;color:var(--text-muted)">${formatDateTime(r.created_at)}</td>
        <td>${resumeBadge(r.upload_status)}</td>
      </tr>`).join('');
    sections.push(`
      <div class="card">
        <div class="card-head"><h3>Resume History (${resumeList.length})</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>File</th><th>Uploaded</th><th>Status</th></tr></thead>
            <tbody>${resumeRows}</tbody>
          </table>
        </div>
      </div>
    `);
  }

  const gapReport = d.skill_gap_report;
  if (gapReport) {
    const matched = gapReport['Matched Skills'] || [];
    const missing = gapReport['Missing Skills'] || [];
    const recs    = gapReport['Recommendations'] || {};
    sections.unshift(`
      <div class="card" style="margin-top:14px;border-color:#C7D2FE;background:#FAFBFF">
        <div class="card-head">
          <h3>Skill Gap Report · ${escapeHtml(gapReport['Job Role'] || 'Active JD')}</h3>
          <span class="badge mono ${Number(gapReport['Match Score']) >= 85 ? 'badge-ok' : 'badge-admin'}">${escapeHtml(String(gapReport['Match Score'] ?? 0))}% Match</span>
        </div>
        ${matched.length ? `<div style="margin-bottom:10px"><div style="font-size:11.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:4px">Matched Skills</div><div class="chip-group">${matched.map(s => `<span class="chip chip-match">${escapeHtml(s)}</span>`).join('')}</div></div>` : ''}
        ${missing.length ? `<div style="margin-bottom:10px"><div style="font-size:11.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:4px">Missing Skills</div><div class="chip-group">${missing.map(s => `<span class="chip chip-miss">${escapeHtml(s)}</span>`).join('')}</div></div>` : ''}
        ${Object.keys(recs).length ? `<div><div style="font-size:11.5px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px">AI Learning Recommendations</div>${Object.entries(recs).map(([sk, rec]) => `<div class="rec-item"><span class="rec-skill">${escapeHtml(sk)}</span><span class="rec-course">${escapeHtml(rec)}</span></div>`).join('')}</div>` : ''}
      </div>
    `);
  }

  if (!sections.length) {
    sections.push(`<div class="card" style="margin-top:14px"><p style="color:var(--text-muted);font-size:14px;margin:0">No resume or profile details have been submitted by this candidate yet.</p></div>`);
  }

  const completion = p.profile_completion || d.profile_completion || 0;
  const candId = p.id || d.id || '';
  modalTitle.textContent = full_name || 'Candidate Profile';
  modalBody.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:16px;flex-wrap:wrap">
      <div style="display:flex;align-items:center;gap:16px">
        <div class="avatar" style="width:52px;height:52px;font-size:17px">${escapeHtml(initials)}</div>
        <div>
          <div style="font-size:17px;font-weight:700;color:var(--text)">${escapeHtml(full_name || '—')}</div>
          <div style="font-size:13.5px;color:var(--text-muted)">${escapeHtml(email)}</div>
          <div style="margin-top:5px">${profileStatusBadge(completion)}</div>
        </div>
      </div>
      ${candId ? `<button type="button" class="btn-delete" id="modalDeleteCandidateBtn" data-delete-id="${escapeHtml(candId)}" data-delete-name="${escapeHtml(full_name || 'Candidate')}" data-delete-email="${escapeHtml(email)}">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>
        Delete Candidate
      </button>` : ''}
    </div>
    ${infoItems.length ? `<div class="detail-info-grid">${infoItems.join('')}</div>` : ''}
    ${sections.join('')}
  `;
}

// ── SHARED DELETE CONFIRMATION & CANDIDATE SYNC ────────────────────────────
function syncDeletedCandidateFromCaches(deletedId) {
  if (deletedId) {
    allCandidatesCache = allCandidatesCache.filter(c => String(c.id) !== String(deletedId));
    renderCandidateSkillFilterPills(allCandidatesCache);
    renderCandidateDirectory(allCandidatesCache);
    if (candidateModal && !candidateModal.hidden) candidateModal.hidden = true;
  }
  loaded.dashboard = false;
  loaded.candidates = false;
  loaded.resumes = false;
  loadOverview();
  const candView = document.getElementById('view-admin-candidates');
  if (candView && !candView.hidden && typeof loadCandidates === 'function') {
    loadCandidates();
  }
}
window.syncDeletedCandidateFromCaches = syncDeletedCandidateFromCaches;

function openAdminDeleteModal({ title, message, confirmLabel, onConfirm, onCancel }) {
  if (!deleteConfirmModal) return;
  pendingDeleteTarget = {
    confirmLabel: confirmLabel || 'Delete',
    onConfirm,
    onCancel,
  };
  if (deleteModalTitle) deleteModalTitle.textContent = title || 'Confirm Delete';
  if (deleteConfirmText) deleteConfirmText.textContent = message || 'Are you sure? This action cannot be undone.';
  if (deleteErrorMsg) {
    deleteErrorMsg.textContent = '';
    deleteErrorMsg.hidden = true;
  }
  confirmDeleteBtn.disabled = false;
  confirmDeleteBtn.textContent = pendingDeleteTarget.confirmLabel;
  deleteConfirmModal.hidden = false;
}
window.openAdminDeleteModal = openAdminDeleteModal;

function openDeleteCandidateModal(id, name, email) {
  if (!id) return;
  const displayName = name || 'this candidate';
  const label = email ? `${displayName} (${email})` : displayName;
  openAdminDeleteModal({
    title: 'Delete Candidate',
    message: `Are you sure you want to permanently delete ${label} and all their resume records? This action cannot be undone.`,
    confirmLabel: 'Delete Candidate',
    onConfirm: async () => {
      await apiFetch(`/api/admin/candidates/${encodeURIComponent(id)}`, { method: 'DELETE' });
      const row = document.querySelector(`#candidatesTbody tr[data-candidate-id="${CSS.escape(id)}"]`);
      if (row) {
        row.style.transition = 'opacity 0.18s ease';
        row.style.opacity = '0';
      }
      setTimeout(() => {
        syncDeletedCandidateFromCaches(id);
      }, row ? 160 : 0);
    },
  });
}

function closeDeleteModal(cancelled = false) {
  const cb = cancelled && pendingDeleteTarget ? pendingDeleteTarget.onCancel : null;
  if (deleteConfirmModal) deleteConfirmModal.hidden = true;
  pendingDeleteTarget = null;
  if (typeof cb === 'function') cb();
}

document.addEventListener('click', (e) => {
  const delBtn = e.target.closest('button[data-delete-id]');
  if (!delBtn) return;
  openDeleteCandidateModal(
    delBtn.dataset.deleteId,
    delBtn.dataset.deleteName,
    delBtn.dataset.deleteEmail,
  );
});

deleteModalCloseBtn?.addEventListener('click', () => closeDeleteModal(true));
cancelDeleteBtn?.addEventListener('click', () => closeDeleteModal(true));
deleteConfirmModal?.addEventListener('click', (e) => {
  if (e.target === deleteConfirmModal) closeDeleteModal(true);
});

confirmDeleteBtn?.addEventListener('click', async () => {
  if (!pendingDeleteTarget || typeof pendingDeleteTarget.onConfirm !== 'function') return;
  const { confirmLabel, onConfirm } = pendingDeleteTarget;
  confirmDeleteBtn.disabled = true;
  confirmDeleteBtn.textContent = 'Deleting…';
  if (deleteErrorMsg) {
    deleteErrorMsg.textContent = '';
    deleteErrorMsg.hidden = true;
  }

  try {
    await onConfirm();
    closeDeleteModal(false);
  } catch (err) {
    if (deleteErrorMsg) {
      deleteErrorMsg.textContent = err.message || 'Delete failed.';
      deleteErrorMsg.hidden = false;
    }
    confirmDeleteBtn.disabled = false;
    confirmDeleteBtn.textContent = confirmLabel;
  }
});

// Modal & Drawer Close Handlers
modalCloseBtn.addEventListener('click', () => { candidateModal.hidden = true; });
candidateModal.addEventListener('click', (e) => { if (e.target === candidateModal) candidateModal.hidden = true; });
if (skillGapModalCloseBtn) {
  skillGapModalCloseBtn.addEventListener('click', () => { skillGapModal.hidden = true; });
  skillGapModal.addEventListener('click', (e) => { if (e.target === skillGapModal) skillGapModal.hidden = true; });
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (deleteConfirmModal && !deleteConfirmModal.hidden) { closeDeleteModal(true); return; }
    if (!candidateModal.hidden) candidateModal.hidden = true;
    if (skillGapModal && !skillGapModal.hidden) skillGapModal.hidden = true;
  }
});

window.openCandidateModal = openCandidateModal;

// ── AI MATCHING & SKILL GAP ENGINE (ADMIN ONLY) ─────────────────────────────
const SAMPLE_JD_TEXT = `Job Title: Data Scientist
Experience: 2+ years of experience in Machine Learning and Python development
Education: Bachelor's or Master's degree in Computer Science, Data Science, or related field

Required Skills:
Python, SQL, Machine Learning, AWS, TensorFlow, Docker, Scikit-learn, Pandas

Preferred Skills:
PyTorch, FastAPI, Kubernetes`;

function setMatchingStatus(msg, isError = false) {
  const el = document.getElementById('matchingStatusMsg');
  if (!el) return;
  el.textContent = msg || '';
  el.className = msg ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
}

function handleSelectedJdFile(file) {
  if (!file) {
    selectedJdFile = null;
    const chip = document.getElementById('jdFileChip');
    if (chip) chip.hidden = true;
    const input = document.getElementById('jdFileInput');
    if (input) input.value = '';
    return;
  }
  const lower = file.name.toLowerCase();
  if (!['.pdf', '.docx', '.txt', '.md'].some(ext => lower.endsWith(ext))) {
    setMatchingStatus('Unsupported JD file format. Use PDF, DOCX, TXT, or MD.', true);
    return;
  }
  selectedJdFile = file;
  const ext = lower.split('.').pop().toUpperCase();
  setText('jdFileExt', ext);
  setText('jdFileName', file.name);
  setText('jdFileSize', formatBytes(file.size));
  const chip = document.getElementById('jdFileChip');
  if (chip) chip.hidden = false;
  setMatchingStatus(`Attached "${file.name}". Click "Parse JD" or "Match & Rank Candidates".`);
}

const jdDropZone = document.getElementById('jdDropZone');
const jdFileInput = document.getElementById('jdFileInput');

jdFileInput?.addEventListener('change', (e) => {
  if (e.target.files?.[0]) handleSelectedJdFile(e.target.files[0]);
});
jdDropZone?.addEventListener('dragover', (e) => {
  e.preventDefault();
  jdDropZone.classList.add('dragover');
});
jdDropZone?.addEventListener('dragleave', () => {
  jdDropZone.classList.remove('dragover');
});
jdDropZone?.addEventListener('drop', (e) => {
  e.preventDefault();
  jdDropZone.classList.remove('dragover');
  if (e.dataTransfer?.files?.[0]) handleSelectedJdFile(e.dataTransfer.files[0]);
});
document.getElementById('jdFileRemoveBtn')?.addEventListener('click', () => handleSelectedJdFile(null));

function tierBadge(tier, score) {
  const s = Number(score) || 0;
  if (s >= 85) return `<span class="badge badge-ok">${escapeHtml(tier || 'Strong Match')}</span>`;
  if (s >= 65) return `<span class="badge badge-admin">${escapeHtml(tier || 'Good Match')}</span>`;
  if (s >= 40) return `<span class="badge badge-warn">${escapeHtml(tier || 'Partial Match')}</span>`;
  return `<span class="badge badge-muted">${escapeHtml(tier || 'Low Match')}</span>`;
}

function renderParsedJd(job) {
  if (!job) return;
  const contentEl = document.getElementById('parsedJdContent');
  if (contentEl) contentEl.hidden = false;

  const badge = document.getElementById('parsedJdRoleBadge');
  if (badge) {
    badge.textContent = job.job_role || 'Parsed';
  }
  setText('parsedJdRole', job.job_role || 'Target Role');
  setText(
    'parsedJdExp',
    job.min_experience_years
      ? `EXPERIENCE: ${job.min_experience_years}+ YEARS`
      : 'EXPERIENCE: UNSPECIFIED (WEIGHTS REDISTRIBUTED)'
  );
  setText(
    'parsedJdEdu',
    (job.education_requirements || []).length
      ? `Education: ${job.education_requirements.join(', ')}`
      : 'Education: Unspecified'
  );

  const reqEl = document.getElementById('parsedJdSkills');
  const reqSkills = job.required_skills || [];
  reqEl.innerHTML = reqSkills.length
    ? reqSkills.map(s => `<span class="parsed-skill-tag">${escapeHtml(s)}</span>`).join('')
    : `<span style="color:var(--text-muted);font-size:12.5px">No required skills detected.</span>`;

  const prefWrap = document.getElementById('parsedJdPreferredWrap');
  const prefEl = document.getElementById('parsedJdPreferred');
  const prefSkills = job.preferred_skills || [];
  if (prefSkills.length) {
    prefWrap.hidden = false;
    prefEl.innerHTML = prefSkills.map(s => `<span class="parsed-skill-tag">${escapeHtml(s)}</span>`).join('');
  } else {
    prefWrap.hidden = true;
    prefEl.innerHTML = '';
  }
}

async function parseCurrentJd() {
  const roleVal = (document.getElementById('jdRoleInput')?.value || '').trim();
  const textVal = (document.getElementById('jdTextInput')?.value || '').trim();
  const file = selectedJdFile || jdFileInput?.files?.[0] || null;

  if (!textVal && !file) {
    setMatchingStatus('Please paste a Job Description or upload a JD file first.', true);
    return null;
  }

  setMatchingStatus('Parsing Job Description and normalizing skills…');
  let resp;
  if (file) {
    const fd = new FormData();
    fd.append('file', file);
    if (textVal) fd.append('jd_text', textVal);
    if (roleVal) fd.append('job_role', roleVal);
    resp = await apiFetch('/parse-jd', { method: 'POST', body: fd });
  } else {
    resp = await apiFetch('/parse-jd', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ jd_text: textVal, job_role: roleVal }),
    });
  }

  if (resp?.job) {
    renderParsedJd(resp.job);
    if (resp.job.raw_text && !textVal && document.getElementById('jdTextInput')) {
      document.getElementById('jdTextInput').value = resp.job.raw_text;
    }
    setMatchingStatus(`Parsed JD for "${resp.job.job_role}" (${(resp.job.required_skills || []).length} normalized skills).`);
    loaded.dashboard = false;
    return resp.job;
  }
  return null;
}

function rankMedalHtml(rank) {
  const cls = rank === 1 ? 'rank-medal-1' : (rank === 2 ? 'rank-medal-2' : (rank === 3 ? 'rank-medal-3' : ''));
  return `<span class="rank-medal mono ${cls}">#${rank}</span>`;
}

function renderMatchingResults(data) {
  const rawList = Array.isArray(data?.ranked_candidates) ? [...data.ranked_candidates] : [];
  rawList.sort((a, b) => {
    const sa = Number(a.overall_score ?? a.matching_score ?? a['Match Score'] ?? 0);
    const sb = Number(b.overall_score ?? b.matching_score ?? b['Match Score'] ?? 0);
    return sb - sa;
  });
  const list = rawList.slice(0, 10);
  const topCount = list.length;
  const topAvg = topCount
    ? (list.reduce((sum, item) => sum + Number(item.overall_score ?? item.matching_score ?? item['Match Score'] ?? 0), 0) / topCount).toFixed(1)
    : '0.0';
  const topStrong = list.filter(item => {
    const scoreVal = Number(item.overall_score ?? item.matching_score ?? item['Match Score'] ?? 0);
    return (item.fit_label || '') === 'Strong Fit' || scoreVal >= 80;
  }).length;

  latestMatchPayload = {
    ...data,
    total_candidates: topCount,
    strong_matches: topStrong,
    average_score: Number(topAvg),
    ranked_candidates: list,
    skill_gap_reports: list.map(item => item.skill_gap_report).filter(Boolean),
  };

  const panel = document.getElementById('matchingResultsPanel');
  if (!panel) return;
  panel.hidden = false;

  setText('embeddingEngineBadge', `Engine: ${data.embedding_backend || 'semantic'}`);
  setText('matchTotalCandidates', String(topCount));
  setText('matchCoverage', `${topCount ? (data.coverage_percent ?? 100) : 0}%`);
  setText('matchStrongCount', String(topStrong));
  setText('matchAvgScore', `${topAvg}%`);

  const body = document.getElementById('matchingLeaderboardBody');
  if (!list.length) {
    body.innerHTML = `<div style="text-align:center;padding:28px;color:var(--text-muted)">No registered candidates found in the database.</div>`;
    return;
  }

  body.innerHTML = list.map((c, idx) => {
    const rank = idx + 1;
    const numScore = Number(c.overall_score ?? c.matching_score ?? c['Match Score'] ?? 0);
    const score = numScore.toFixed(1);
    const fitLabel = c.fit_label || (numScore >= 80 ? 'Strong Fit' : (numScore >= 60 ? 'Moderate Fit' : 'Low Fit'));
    const fitCls = numScore >= 80 ? 'fit-strong' : (numScore >= 60 ? 'fit-moderate' : 'fit-low');
    const candName = c.name || c.candidate_name || c.Candidate || '—';
    const candEmail = c.email || c.candidate_email || '';
    const expYrs = Number(c.years_of_experience ?? c.experience_years_estimated ?? 0);

    const semVal = Number(c.semantic_score ?? 0).toFixed(1);
    const skillVal = Number(c.skill_score ?? 0).toFixed(1);
    const expVal = Math.round(Number(c.experience_score ?? 0));
    const eduVal = Math.round(Number(c.education_score ?? 0));

    const matched = c.matched_skills || c['Matched Skills'] || [];
    const missing = c.missing_skills || c['Missing Skills'] || [];
    const matchedHtml = matched.map(s => `<span class="skill-tag-match">&#x2713; ${escapeHtml(s)}</span>`).join('');
    const missingHtml = missing.map(s => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(s)}</span>`).join('');

    return `
      <div class="leaderboard-row">
        <div class="lb-rank">#${rank}</div>
        <div>
          <div class="lb-name">${escapeHtml(candName)}</div>
          <div class="lb-sub">${escapeHtml(candEmail)} • ${escapeHtml(String(expYrs))} yrs exp</div>
        </div>
        <div>
          <div class="lb-score-val">${score}%</div>
          <span class="lb-fit-label ${fitCls}">${escapeHtml(fitLabel)}</span>
        </div>
        <div class="lb-pills-grid">
          <span class="metric-pill pill-sem">SEM: ${semVal}%</span>
          <span class="metric-pill pill-skill">SKILL: ${skillVal}%</span>
          <span class="metric-pill pill-slate">EXP: ${expVal}%</span>
          <span class="metric-pill pill-slate">EDU: ${eduVal}%</span>
        </div>
        <div class="lb-skills-wrap">
          ${matchedHtml}${missingHtml || ''}
        </div>
        <div>
          <button type="button" class="lb-action-btn" onclick="openSkillGapModal('${escapeHtml(c.candidate_id)}')">View Skill Gap Report</button>
        </div>
      </div>
    `;
  }).join('');
}

async function runCandidateMatching() {
  const parseBtn = document.getElementById('parseJdBtn');
  const matchBtn = document.getElementById('runMatchingBtn');
  try {
    if (parseBtn) parseBtn.disabled = true;
    if (matchBtn) matchBtn.disabled = true;

    const file = selectedJdFile || jdFileInput?.files?.[0] || null;
    if (file) {
      await parseCurrentJd();
    }

    const roleVal = (document.getElementById('jdRoleInput')?.value || '').trim();
    const textVal = (document.getElementById('jdTextInput')?.value || '').trim();

    setMatchingStatus('Running AI semantic matching, ranking & 100% skill gap analysis…');
    const payload = file ? {} : { jd_text: textVal, job_role: roleVal };
    const data = await apiFetch('/match-candidates', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (data?.job) renderParsedJd(data.job);
    renderMatchingResults(data);
    loaded.dashboard = false;
    const shownCount = (latestMatchPayload?.ranked_candidates || []).length;
    setMatchingStatus(`Ranked ${shownCount} candidate(s) with 100% Skill Gap Reports generated.`);
  } catch (err) {
    setMatchingStatus(err.message || 'Matching failed.', true);
  } finally {
    if (parseBtn) parseBtn.disabled = false;
    if (matchBtn) matchBtn.disabled = false;
  }
}

function downloadJsonFile(filename, data) {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function openSkillGapModal(candidateId) {
  if (!skillGapModal) return;
  skillGapModal.hidden = false;
  skillGapModalTitle.textContent = 'Candidate Skill Gap Report';
  skillGapModalBody.innerHTML = `<div class="skeleton" style="height:70px;margin-bottom:12px"></div><div class="skeleton" style="height:180px"></div>`;

  try {
    const report = await apiFetch(`/skill-gap-report/${encodeURIComponent(candidateId)}`);
    const details = report.details || {};
    const matched = report['Matched Skills'] || [];
    const missing = report['Missing Skills'] || [];
    const recs = report['Recommendations'] || {};

    const cleanReportJson = {
      Candidate: report.Candidate,
      'Job Role': report['Job Role'],
      'Match Score': report['Match Score'],
      'Matched Skills': matched,
      'Missing Skills': missing,
      Recommendations: recs,
    };

    skillGapModalTitle.textContent = report.Candidate || 'Candidate Report';
    skillGapModalBody.innerHTML = `
      <div class="detail-info-grid">
        <div class="detail-info-item"><span>Job Role</span><strong>${escapeHtml(report['Job Role'] || '—')}</strong></div>
        <div class="detail-info-item"><span>Match Score</span><strong class="mono" style="color:${Number(report['Match Score']) >= 85 ? 'var(--success)' : 'var(--primary)'}">${escapeHtml(String(report['Match Score'] ?? 0))}%</strong></div>
      </div>

      <div style="margin-bottom:14px">
        <span class="score-pill mono">Skill ${escapeHtml(String(details.skill_score ?? '—'))}%</span>
        <span class="score-pill mono">Semantic ${escapeHtml(String(details.semantic_score ?? '—'))}%</span>
        <span class="score-pill mono">Experience ${escapeHtml(String(details.experience_score ?? '—'))}%</span>
        <span class="score-pill mono">Education ${escapeHtml(String(details.education_score ?? '—'))}%</span>
      </div>

      <div class="card">
        <div class="card-head"><h3>Matched Skills (${matched.length})</h3></div>
        ${matched.length
          ? `<div class="chip-group">${matched.map(s => `<span class="skill-tag-match">&#x2713; ${escapeHtml(s)}</span>`).join('')}</div>`
          : `<p style="color:var(--text-muted);font-size:13.5px;margin:0">No required JD skills matched yet.</p>`}
      </div>

      <div class="card">
        <div class="card-head"><h3>Missing Skills (${missing.length})</h3></div>
        ${missing.length
          ? `<div class="chip-group">${missing.map(s => `<span class="skill-tag-miss">&#x2717; ${escapeHtml(s)}</span>`).join('')}</div>`
          : `<p style="color:var(--success);font-size:13.5px;margin:0">Zero missing skills — candidate covers 100% of required JD skills.</p>`}
      </div>

      <div class="card">
        <div class="card-head"><h3>AI Learning Path</h3></div>
        ${Object.keys(recs).length
          ? Object.entries(recs).map(([skill, course]) => `
              <div class="rec-item">
                <span class="rec-skill">${escapeHtml(skill)}</span>
                <span class="rec-course">${escapeHtml(course)}</span>
              </div>
            `).join('')
          : `<p style="color:var(--text-muted);font-size:13.5px;margin:0">No upskilling recommendations needed.</p>`}
      </div>

      <div style="display:flex;gap:10px;justify-content:flex-end;flex-wrap:wrap;margin-top:12px">
        <button type="button" class="btn btn-secondary btn-sm" id="printSkillGapBtn">Print Report</button>
        <button type="button" class="btn btn-sm" id="downloadSkillGapJsonBtn">Download JSON</button>
      </div>
    `;

    document.getElementById('downloadSkillGapJsonBtn')?.addEventListener('click', () => {
      const slug = (report.Candidate || 'candidate').toLowerCase().replace(/[^a-z0-9]+/g, '-');
      downloadJsonFile(`skill-gap-${slug}.json`, cleanReportJson);
    });
    document.getElementById('printSkillGapBtn')?.addEventListener('click', () => window.print());
  } catch (err) {
    skillGapModalBody.innerHTML = `<p style="color:var(--danger);text-align:center;padding:32px">${escapeHtml(err.message || 'Failed to load skill gap report.')}</p>`;
  }
}

window.openSkillGapModal = openSkillGapModal;

document.getElementById('loadSampleJdBtn')?.addEventListener('click', () => {
  const roleEl = document.getElementById('jdRoleInput');
  const textEl = document.getElementById('jdTextInput');
  if (roleEl) roleEl.value = 'Data Scientist';
  if (textEl) textEl.value = SAMPLE_JD_TEXT;
  setMatchingStatus('Loaded sample Data Scientist JD. Click "Parse JD" or "Match & Rank Candidates".');
});

document.getElementById('parseJdBtn')?.addEventListener('click', async () => {
  try {
    await parseCurrentJd();
  } catch (err) {
    setMatchingStatus(err.message || 'Failed to parse JD.', true);
  }
});

document.getElementById('runMatchingBtn')?.addEventListener('click', runCandidateMatching);

document.getElementById('exportAllReportsBtn')?.addEventListener('click', () => {
  if (!latestMatchPayload?.skill_gap_reports) return;
  downloadJsonFile('all-candidate-skill-gap-reports.json', latestMatchPayload.skill_gap_reports);
});

// ── RESUME RECORDS ───────────────────────────────────────────────────────────
async function loadResumes() {
  const tbody = document.getElementById('resumesTbody');
  tbody.innerHTML = `<tr><td colspan="5"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;

  try {
    const data = await apiFetch('/api/admin/resumes');
    const list = Array.isArray(data) ? data : (data.resumes || []);

    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;padding:28px;color:var(--text-muted)">No resumes uploaded yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = list.map(r => `
      <tr>
        <td><strong>${escapeHtml(r.candidate_name || '—')}</strong><div style="font-size:12px;color:var(--text-muted)">${escapeHtml(r.candidate_email || '')}</div></td>
        <td style="font-size:13px;color:var(--text-secondary)">${escapeHtml(r.file_name || '—')}</td>
        <td style="font-size:12.5px;color:var(--text-muted)">${formatDateTime(r.created_at)}</td>
        <td>${resumeBadge(r.upload_status)}</td>
        <td style="text-align:right"><button type="button" class="btn btn-sm btn-secondary" onclick="openCandidateModal('${escapeHtml(r.candidate_id)}')">Inspect Profile</button></td>
      </tr>
    `).join('');
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;padding:24px;color:var(--danger)">Failed to load resume records.</td></tr>`;
    console.error(err);
  }
}

adminLogoutBtn.addEventListener('click', () => signOut());
document.getElementById('topbarSignOutBtn')?.addEventListener('click', () => signOut());

// ── BOOTSTRAP ────────────────────────────────────────────────────────────────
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

  adminApp.hidden = false;
  applySidebarState();

  const hash = window.location.hash.replace('#', '');
  const startPage = pageSections[hash] ? hash : 'dashboard';
  navigateTo(startPage);
}

bootstrap();
