/* global apiFetch, getToken, clearToken, fetchCurrentSession, signOut, escapeHtml */

'use strict';

(function initHrManagerPortal() {
  const HR_SIDEBAR_KEY = 'rc_hr_sidebar_collapsed';

  const PAGE_TITLES = {
    dashboard:         'HR Dashboard',
    candidates:        'Candidates',
    screening:         'Resume Screening',
    matching:          'AI Candidate Matching & Skill Gap',
    'voice-screening': 'AI Voice Screening',
    interview:         'AI Interview & Evaluation Engine',
    analytics:         'Pipeline, Skill-Gap & ATS Analytics',
    feedback:          'Feedback / UAT',
  };

  const hrApp              = document.getElementById('hrApp');
  const sidebar            = document.getElementById('sidebar');
  const sidebarOverlay     = document.getElementById('sidebarOverlay');
  const collapseSidebarBtn = document.getElementById('collapseSidebarBtn');
  const mobileMenuBtn      = document.getElementById('mobileMenuBtn');
  const topbarPageTitle    = document.getElementById('topbarPageTitle');
  const hrLogoutBtn        = document.getElementById('hrLogoutBtn');

  const navItems = Array.from(document.querySelectorAll('.nav-item[data-page]'));

  const pageSections = {
    dashboard:         document.getElementById('view-hr-dashboard'),
    candidates:        document.getElementById('view-hr-candidates'),
    screening:         document.getElementById('view-hr-screening'),
    matching:          document.getElementById('view-hr-matching'),
    'voice-screening': document.getElementById('view-hr-voice-screening'),
    interview:         document.getElementById('view-hr-interview'),
    analytics:         document.getElementById('view-hr-analytics'),
    feedback:          document.getElementById('view-hr-feedback'),
  };

  const candidateModal      = document.getElementById('candidateModal');
  const modalCloseBtn       = document.getElementById('modalCloseBtn');
  const modalBody           = document.getElementById('modalBody');
  const modalTitle          = document.getElementById('modalTitle');
  const skillGapModal       = document.getElementById('skillGapModal');
  const skillGapModalClose  = document.getElementById('skillGapModalCloseBtn');
  const skillGapModalBody   = document.getElementById('skillGapModalBody');
  const skillGapModalTitle  = document.getElementById('skillGapModalTitle');
  const deleteConfirmModal  = document.getElementById('deleteConfirmModal');
  const deleteModalTitle    = document.getElementById('deleteModalTitle');
  const deleteModalCloseBtn = document.getElementById('deleteModalCloseBtn');
  const deleteConfirmText   = document.getElementById('deleteConfirmText');
  const deleteErrorMsg      = document.getElementById('deleteErrorMsg');
  const cancelDeleteBtn     = document.getElementById('cancelDeleteBtn');
  const confirmDeleteBtn    = document.getElementById('confirmDeleteBtn');

  let allCandidatesCache = [];
  let activeSkillFilter = '';
  let searchTimer = null;
  let pendingDeleteTarget = null;
  let latestMatchPayload = null;
  let selectedJdFile = null;
  let selectedHrResumeFile = null;
  let recordedAudioBlob = null;
  let recordedAudioFilename = 'voice_answer.wav';
  let activeMediaRecorder = null;
  let activeMediaStream = null;
  let recordedChunks = [];
  let activeSpeechRec = null;
  let selectedFeedbackRating = 5;
  const loaded = {};

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function formatDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  }

  function formatDateTime(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString(undefined, {
      month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit',
    });
  }

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function getInitials(name, email) {
    const src = (name || email || 'HM').trim();
    const parts = src.split(/\s+/);
    return parts.length >= 2
      ? (parts[0][0] + parts[1][0]).toUpperCase()
      : src.slice(0, 2).toUpperCase();
  }

  function resumeBadge(status) {
    const map = {
      parsed:     ['badge-ok',    'Parsed'],
      processing: ['badge-warn',  'Processing'],
      uploaded:   ['badge-warn',  'Uploaded'],
      failed:     ['badge-err',   'Failed'],
    };
    const [cls, label] = map[status] || ['badge-muted', status === 'not_uploaded' ? 'No Resume' : (status || 'No Resume')];
    return `<span class="badge ${cls}">${escapeHtml(label)}</span>`;
  }

  function profileStatusBadge(completion) {
    const val = Number(completion || 0);
    if (val >= 80) return `<span class="badge badge-ok">Completed (${val}%)</span>`;
    if (val > 10)  return `<span class="badge badge-admin">In Progress (${val}%)</span>`;
    return `<span class="badge badge-muted">Starter (${val}%)</span>`;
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

  // Expose shared helpers on window for milestone3_admin.js
  window.setText = setText;
  window.formatDateTime = formatDateTime;
  window.skillGapModal = skillGapModal;
  window.skillGapModalTitle = skillGapModalTitle;
  window.skillGapModalBody = skillGapModalBody;
  window.downloadJsonFile = downloadJsonFile;
  window.loaded = loaded;

  // ── SIDEBAR & ROUTING ───────────────────────────────────────────────────────
  function resolveHrPage(raw) {
    const normalized = raw === 'resumes' ? 'screening' : raw;
    return pageSections[normalized] ? normalized : 'dashboard';
  }

  function applySidebarState() {
    const collapsed = localStorage.getItem(HR_SIDEBAR_KEY) === '1';
    hrApp.classList.toggle('sidebar-collapsed', collapsed);
  }

  collapseSidebarBtn?.addEventListener('click', () => {
    const next = !hrApp.classList.contains('sidebar-collapsed');
    hrApp.classList.toggle('sidebar-collapsed', next);
    localStorage.setItem(HR_SIDEBAR_KEY, next ? '1' : '0');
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

  function navigateTo(page) {
    const target = resolveHrPage(page);
    Object.entries(pageSections).forEach(([key, el]) => {
      if (el) el.hidden = key !== target;
    });
    navItems.forEach(btn => {
      btn.classList.toggle('active', btn.dataset.page === target);
    });
    if (topbarPageTitle) topbarPageTitle.textContent = PAGE_TITLES[target] || 'HR Dashboard';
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
    navigateTo(page);
  });

  function loadPageData(page) {
    if (page === 'dashboard') {
      loaded.dashboard = true;
      loadHrDashboard();
    } else if (page === 'candidates' && !loaded.candidates) {
      loaded.candidates = true;
      loadCandidates(document.getElementById('candidateSearchInput')?.value.trim() || '');
    } else if (page === 'screening') {
      loaded.screening = true;
      loadResumes();
    } else if (page === 'voice-screening') {
      loadVoiceCandidateDropdown();
      loadVoiceScreenings();
    } else if (page === 'interview' && window.loadAdminInterviewTab) {
      window.loadAdminInterviewTab();
    } else if (page === 'analytics') {
      loadAnalytics();
    } else if (page === 'feedback') {
      loadFeedbackSummary();
    }
  }

  // ── 1. HR DASHBOARD OVERVIEW ────────────────────────────────────────────────
  async function loadHrDashboard() {
    try {
      const [overview, analytics, atsData] = await Promise.all([
        apiFetch('/api/admin/overview'),
        apiFetch('/api/admin/analytics').catch(() => ({})),
        apiFetch('/api/ats/overview?provider=all&limit=10').catch(() => ({})),
      ]);

      const stats = overview.stats || {};
      const sum = analytics.summary || {};
      const logs = atsData.logs || [];

      setText('hrStatTotalCandidates', String(sum.total_candidates ?? stats.total_candidates ?? 0));
      setText('hrStatPoolSplit', `${sum.direct_candidates ?? 0} direct • ${sum.ats_imported_candidates ?? 0} ATS-imported`);

      const hiringRate = stats.hiring_success_rate ?? 0;
      setText('hrStatHiringSuccess', `${Number(hiringRate).toFixed(1)}%`);
      setText('hrStatHiringSuccessSub', `${sum.selected_count ?? 0} Selected / ${sum.hold_count ?? 0} Hold`);

      const intTotal = stats.interviews_completed ?? sum.total_interviews ?? 0;
      setText('hrStatInterviews', String(intTotal));
      setText('hrStatInterviewAvg', `${Number(sum.avg_interview_score ?? 0).toFixed(1)}% avg score`);

      const satPct = stats.user_satisfaction_pct ?? 0;
      const fbCnt = stats.feedback_responses ?? 0;
      setText('hrStatSatisfaction', fbCnt ? `${Number(satPct).toFixed(1)}%` : '—');
      setText('hrStatSatisfactionSub', fbCnt ? `${fbCnt} UAT rating${fbCnt === 1 ? '' : 's'} (target ≥85%)` : 'No UAT ratings yet');

      renderRecentCandidates(overview.recent_candidates || []);
      renderRecentAtsTimeline(logs, overview.recent_resume_activity || []);
    } catch (err) {
      console.error('HR dashboard load failed:', err);
    }
  }
  window.loadOverview = loadHrDashboard;

  function renderRecentCandidates(list) {
    const tbody = document.getElementById('hrRecentCandidatesTbody');
    if (!tbody) return;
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
            <button type="button" class="btn btn-sm btn-secondary" data-inspect-id="${escapeHtml(c.id)}">Inspect Profile</button>
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('button[data-inspect-id]').forEach(btn => {
      btn.addEventListener('click', () => openCandidateModal(btn.dataset.inspectId));
    });
  }

  function renderRecentAtsTimeline(logs, resumesFallback = []) {
    const container = document.getElementById('hrRecentAtsTimeline');
    if (!container) return;
    if (logs.length) {
      container.innerHTML = logs.slice(0, 8).map(log => {
        const ok = String(log.result || '').toLowerCase().startsWith('success');
        return `
          <div class="activity-item">
            <div style="min-width:0">
              <strong style="display:block;font-size:13.5px">${escapeHtml(log.candidate_name || 'Candidate')} · <span style="color:#2563EB">${escapeHtml(String(log.provider || '').toUpperCase())}</span></strong>
              <div style="font-size:12.5px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${escapeHtml(log.action)}: ${escapeHtml(log.status_pushed || '—')}</div>
            </div>
            <div style="display:flex;align-items:center;gap:10px;flex-shrink:0">
              <span>${formatDateTime(log.created_at)}</span>
              <span class="badge ${ok ? 'badge-ok' : 'badge-err'}">${escapeHtml(ok ? 'Synced' : 'Failed')}</span>
            </div>
          </div>
        `;
      }).join('');
      return;
    }
    if (resumesFallback.length) {
      container.innerHTML = resumesFallback.slice(0, 6).map(r => `
        <div class="activity-item">
          <div style="min-width:0">
            <strong style="display:block;font-size:13.5px">${escapeHtml(r.candidate_name || 'Candidate')}</strong>
            <div style="font-size:12.5px;color:var(--text-muted)">${escapeHtml(r.file_name || 'Resume')}</div>
          </div>
          <div style="display:flex;align-items:center;gap:10px;flex-shrink:0">
            <span>${formatDateTime(r.created_at)}</span>
            ${resumeBadge(r.upload_status)}
          </div>
        </div>
      `).join('');
      return;
    }
    container.innerHTML = `<div class="empty-state" style="padding:24px"><p style="margin:0">No pipeline activity recorded yet.</p></div>`;
  }

  // ── 2. CANDIDATES DIRECTORY & PROFILE MODAL ─────────────────────────────────
  function renderCandidateSkillFilterPills(list) {
    const wrap = document.getElementById('candidateSkillFilters');
    if (!wrap) return;
    const counts = {};
    list.forEach(c => {
      (c.skills || []).forEach(sk => { counts[sk] = (counts[sk] || 0) + 1; });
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

  function renderCandidateDirectory(list) {
    const tbody = document.getElementById('candidatesTbody');
    const countEl = document.getElementById('candidateCount');
    const filtered = activeSkillFilter
      ? list.filter(c => (c.skills || []).some(s => s.toLowerCase() === activeSkillFilter.toLowerCase()))
      : list;

    if (countEl) countEl.textContent = `${filtered.length} candidate${filtered.length !== 1 ? 's' : ''}`;
    if (!tbody) return;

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
              <button type="button" class="btn btn-sm btn-secondary" data-inspect-id="${escapeHtml(c.id)}">Inspect Profile</button>
              <button type="button" class="btn-delete" data-delete-id="${escapeHtml(c.id)}" data-delete-name="${escapeHtml(c.full_name || 'Candidate')}" data-delete-email="${escapeHtml(c.email || '')}">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>
                Delete
              </button>
            </div>
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('button[data-inspect-id]').forEach(btn => {
      btn.addEventListener('click', () => openCandidateModal(btn.dataset.inspectId));
    });
  }

  async function loadCandidates(query) {
    const tbody = document.getElementById('candidatesTbody');
    if (tbody) tbody.innerHTML = `<tr><td colspan="6"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;
    try {
      const qs = query ? `?q=${encodeURIComponent(query)}` : '';
      const data = await apiFetch(`/api/admin/candidates${qs}`);
      allCandidatesCache = Array.isArray(data) ? data : (data.candidates || []);
      renderCandidateSkillFilterPills(allCandidatesCache);
      renderCandidateDirectory(allCandidatesCache);
      return allCandidatesCache;
    } catch (err) {
      if (tbody) tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load candidates.</td></tr>`;
      console.error(err);
      return [];
    }
  }

  document.getElementById('candidateSearchInput')?.addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      loaded.candidates = true;
      loadCandidates(e.target.value.trim());
    }, 220);
  });

  async function openCandidateModal(candidateId) {
    if (!candidateModal) return;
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

  async function openCandidateProfileByIdOrEmail(candidateId, email, name = 'Candidate') {
    if (candidateId) return openCandidateModal(candidateId);
    const cleanEmail = String(email || '').trim().toLowerCase();
    const cachedMatch = allCandidatesCache.find(c => cleanEmail && String(c.email || '').toLowerCase() === cleanEmail);
    if (cachedMatch?.id) return openCandidateModal(cachedMatch.id);
    if (cleanEmail) {
      try {
        const resp = await apiFetch(`/api/admin/candidates?q=${encodeURIComponent(cleanEmail)}`);
        const match = (resp.candidates || []).find(c => String(c.email || '').toLowerCase() === cleanEmail);
        if (match?.id) return openCandidateModal(match.id);
      } catch {
        // Fallback notice below
      }
    }
    if (!candidateModal) return;
    candidateModal.hidden = false;
    modalTitle.textContent = `${name} · Preview Profile`;
    modalBody.innerHTML = `<div class="empty-state" style="padding:28px"><p style="margin:0;color:#475569">No registered candidate profile exists for <strong>${escapeHtml(cleanEmail || name)}</strong>.</p></div>`;
  }
  window.openCandidateProfileByIdOrEmail = openCandidateProfileByIdOrEmail;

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
      sections.push(`<div class="card" style="margin-top:14px"><div class="card-head"><h3>Professional Summary</h3></div><p style="font-size:13.5px;color:var(--text-secondary);margin:0;white-space:pre-line">${escapeHtml(summary)}</p></div>`);
    }
    if (skillsList.length) {
      sections.push(`<div class="card"><div class="card-head"><h3>Skills (${skillsList.length})</h3></div><div class="chip-group">${skillsList.map(s => `<span class="chip">${escapeHtml(s.skill_name || s)}</span>`).join('')}</div></div>`);
    }
    if (expList.length) {
      sections.push(`<div class="card"><div class="card-head"><h3>Work Experience (${expList.length})</h3></div><div class="entries-list">${expList.map(ex => `<div class="entry-card"><div class="entry-head"><div><strong>${escapeHtml(ex.job_title || 'Role')}</strong><div class="entry-sub">${escapeHtml(ex.company || '')}</div></div><div class="entry-sub">${escapeHtml(ex.start_date || '')}${ex.end_date ? ' – ' + escapeHtml(ex.end_date) : ''}</div></div>${ex.description ? `<div class="entry-desc">${escapeHtml(ex.description)}</div>` : ''}</div>`).join('')}</div></div>`);
    }
    if (eduList.length) {
      sections.push(`<div class="card"><div class="card-head"><h3>Education (${eduList.length})</h3></div><div class="entries-list">${eduList.map(ed => `<div class="entry-card"><div class="entry-head"><div><strong>${escapeHtml(ed.degree || 'Degree')}${ed.field_of_study ? ' in ' + escapeHtml(ed.field_of_study) : ''}</strong><div class="entry-sub">${escapeHtml(ed.institution || '')}</div></div><div class="entry-sub">${ed.graduation_year ? escapeHtml(String(ed.graduation_year)) : ''}${ed.grade ? ' · ' + escapeHtml(ed.grade) : ''}</div></div></div>`).join('')}</div></div>`);
    }
    if (projList.length) {
      sections.push(`<div class="card"><div class="card-head"><h3>Projects (${projList.length})</h3></div><div class="entries-list">${projList.map(pr => `<div class="entry-card"><div class="entry-head"><div><strong>${escapeHtml(pr.project_name || 'Project')}</strong>${pr.technologies ? `<div class="entry-sub">${escapeHtml(pr.technologies)}</div>` : ''}</div>${pr.project_url ? `<a href="${escapeHtml(pr.project_url)}" target="_blank" rel="noopener" style="font-size:12.5px">View ↗</a>` : ''}</div>${pr.description ? `<div class="entry-desc">${escapeHtml(pr.description)}</div>` : ''}</div>`).join('')}</div></div>`);
    }
    if (certList.length) {
      sections.push(`<div class="card"><div class="card-head"><h3>Certifications (${certList.length})</h3></div><div class="entries-list">${certList.map(c => `<div class="entry-card"><div class="entry-head"><div><strong>${escapeHtml(c.certification_name || 'Certification')}</strong><div class="entry-sub">${escapeHtml(c.issuing_organization || '')}${c.issue_date ? ' · ' + escapeHtml(c.issue_date) : ''}</div></div>${c.credential_url ? `<a href="${escapeHtml(c.credential_url)}" target="_blank" rel="noopener" style="font-size:12.5px">Verify ↗</a>` : ''}</div></div>`).join('')}</div></div>`);
    }
    if (resumeList.length) {
      sections.push(`<div class="card"><div class="card-head"><h3>Uploaded Resumes (${resumeList.length})</h3></div><div class="table-wrap"><table><thead><tr><th>File</th><th>Uploaded</th><th>Status</th></tr></thead><tbody>${resumeList.map(r => `<tr><td style="font-weight:500">${escapeHtml(r.file_name)}</td><td style="color:var(--text-muted);font-size:12.5px">${formatDateTime(r.created_at)}</td><td>${resumeBadge(r.upload_status)}</td></tr>`).join('')}</tbody></table></div></div>`);
    }

    const candId = p.id || d.id || '';
    const completion = p.profile_completion ?? d.profile_completion ?? 0;
    modalTitle.textContent = full_name || email || 'Candidate Profile';
    modalBody.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:18px;flex-wrap:wrap">
        <div style="display:flex;align-items:center;gap:14px">
          <div class="avatar" style="width:48px;height:48px;font-size:16px">${escapeHtml(initials)}</div>
          <div>
            <div style="font-size:17px;font-weight:700;color:var(--text)">${escapeHtml(full_name || '—')}</div>
            <div style="font-size:13.5px;color:var(--text-muted)">${escapeHtml(email)}</div>
            <div style="margin-top:5px">${profileStatusBadge(completion)}</div>
          </div>
        </div>
        ${candId ? `<button type="button" class="btn-delete" data-delete-id="${escapeHtml(candId)}" data-delete-name="${escapeHtml(full_name || 'Candidate')}" data-delete-email="${escapeHtml(email)}">Delete Candidate</button>` : ''}
      </div>
      ${infoItems.length ? `<div class="detail-info-grid">${infoItems.join('')}</div>` : ''}
      ${sections.join('')}
    `;
  }

  // ── SHARED DELETE CONFIRMATION MODAL ────────────────────────────────────────
  function syncDeletedCandidateFromCaches(deletedId) {
    if (deletedId) {
      allCandidatesCache = allCandidatesCache.filter(c => String(c.id) !== String(deletedId));
      renderCandidateSkillFilterPills(allCandidatesCache);
      renderCandidateDirectory(allCandidatesCache);
      if (candidateModal && !candidateModal.hidden) candidateModal.hidden = true;
    }
    loaded.dashboard = false;
    loadHrDashboard();
  }
  window.syncDeletedCandidateFromCaches = syncDeletedCandidateFromCaches;

  function openAdminDeleteModal({ title, message, confirmLabel, onConfirm, onCancel }) {
    if (!deleteConfirmModal) return;
    pendingDeleteTarget = { confirmLabel: confirmLabel || 'Delete', onConfirm, onCancel };
    if (deleteModalTitle) deleteModalTitle.textContent = title || 'Confirm Delete';
    if (deleteConfirmText) deleteConfirmText.textContent = message || 'Are you sure? This action cannot be undone.';
    if (deleteErrorMsg) { deleteErrorMsg.textContent = ''; deleteErrorMsg.hidden = true; }
    if (confirmDeleteBtn) {
      confirmDeleteBtn.disabled = false;
      confirmDeleteBtn.textContent = pendingDeleteTarget.confirmLabel;
    }
    deleteConfirmModal.hidden = false;
  }
  window.openAdminDeleteModal = openAdminDeleteModal;

  function openDeleteCandidateModal(id, name, email) {
    if (!id) return;
    const label = email ? `${name || 'this candidate'} (${email})` : (name || 'this candidate');
    openAdminDeleteModal({
      title: 'Delete Candidate',
      message: `Are you sure you want to permanently delete ${label} and all their resume records? This action cannot be undone.`,
      confirmLabel: 'Delete Candidate',
      onConfirm: async () => {
        await apiFetch(`/api/admin/candidates/${encodeURIComponent(id)}`, { method: 'DELETE' });
        syncDeletedCandidateFromCaches(id);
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
    openDeleteCandidateModal(delBtn.dataset.deleteId, delBtn.dataset.deleteName, delBtn.dataset.deleteEmail);
  });

  deleteModalCloseBtn?.addEventListener('click', () => closeDeleteModal(true));
  cancelDeleteBtn?.addEventListener('click', () => closeDeleteModal(true));
  deleteConfirmModal?.addEventListener('click', (e) => { if (e.target === deleteConfirmModal) closeDeleteModal(true); });

  confirmDeleteBtn?.addEventListener('click', async () => {
    if (!pendingDeleteTarget || typeof pendingDeleteTarget.onConfirm !== 'function') return;
    const { confirmLabel, onConfirm } = pendingDeleteTarget;
    confirmDeleteBtn.disabled = true;
    confirmDeleteBtn.textContent = 'Deleting…';
    if (deleteErrorMsg) { deleteErrorMsg.textContent = ''; deleteErrorMsg.hidden = true; }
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

  modalCloseBtn?.addEventListener('click', () => { if (candidateModal) candidateModal.hidden = true; });
  candidateModal?.addEventListener('click', (e) => { if (e.target === candidateModal) candidateModal.hidden = true; });
  skillGapModalClose?.addEventListener('click', () => { if (skillGapModal) skillGapModal.hidden = true; });
  skillGapModal?.addEventListener('click', (e) => { if (e.target === skillGapModal) skillGapModal.hidden = true; });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (deleteConfirmModal && !deleteConfirmModal.hidden) { closeDeleteModal(true); return; }
      if (candidateModal && !candidateModal.hidden) candidateModal.hidden = true;
      if (skillGapModal && !skillGapModal.hidden) skillGapModal.hidden = true;
    }
  });

  // ── 3. RESUME SCREENING ─────────────────────────────────────────────────────
  function setHrResumeMsg(text, isError = false) {
    const el = document.getElementById('hrResumeParseMsg');
    if (!el) return;
    el.textContent = text || '';
    el.className = text ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
  }

  document.getElementById('hrResumeFileInput')?.addEventListener('change', (e) => {
    const file = e.target.files?.[0] || null;
    selectedHrResumeFile = file;
    setText('hrResumeFileLabel', file ? `${file.name} (${formatBytes(file.size)})` : 'No file selected');
    setHrResumeMsg('');
  });

  document.getElementById('hrParseResumeBtn')?.addEventListener('click', async () => {
    if (!selectedHrResumeFile) {
      setHrResumeMsg('Please choose a PDF or DOCX resume file first.', true);
      return;
    }
    const btn = document.getElementById('hrParseResumeBtn');
    btn.disabled = true;
    setHrResumeMsg('Parsing resume and extracting skills…');
    try {
      const fd = new FormData();
      fd.append('file', selectedHrResumeFile);
      const res = await apiFetch('/api/resumes/parse', { method: 'POST', body: fd });
      const pd = res.profile_data || {};
      const skills = pd.skills || [];
      const preview = document.getElementById('hrParsedResumePreview');
      const meta = document.getElementById('hrParsedResumeMeta');
      const skillsWrap = document.getElementById('hrParsedResumeSkills');
      if (preview && meta && skillsWrap) {
        preview.hidden = false;
        meta.innerHTML = `
          <div class="detail-info-item"><span>Extracted Name</span><strong>${escapeHtml(pd.full_name || res.file_name || '—')}</strong></div>
          <div class="detail-info-item"><span>Email</span><strong>${escapeHtml(pd.email || '—')}</strong></div>
        `;
        skillsWrap.innerHTML = skills.length
          ? skills.map(sk => `<span class="parsed-skill-tag">${escapeHtml(sk)}</span>`).join('')
          : `<span style="color:var(--text-muted);font-size:13px">No technical keywords detected.</span>`;
      }
      setHrResumeMsg(`Parsed "${res.file_name}" successfully (${skills.length} skill(s) extracted).`);
      loadResumes();
    } catch (err) {
      setHrResumeMsg(err.message || 'Resume parsing failed.', true);
    } finally {
      btn.disabled = false;
    }
  });

  async function loadResumes() {
    const tbody = document.getElementById('resumesTbody');
    if (!tbody) return;
    tbody.innerHTML = `<tr><td colspan="6"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;
    try {
      const data = await apiFetch('/api/admin/resumes');
      const list = Array.isArray(data) ? data : (data.resumes || []);
      if (!list.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:28px;color:var(--text-muted)">No resumes uploaded yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = list.map(r => {
        const skills = Array.isArray(r.extracted_skills) ? r.extracted_skills : [];
        const chips = skills.slice(0, 4).map(s => `<span class="chip" style="padding:2px 8px;font-size:11px">${escapeHtml(s)}</span>`).join('');
        const extra = skills.length > 4 ? `<span class="score-pill" style="margin:0">+${skills.length - 4}</span>` : '';
        return `
          <tr>
            <td><strong>${escapeHtml(r.candidate_name || r.parsed_name || '—')}</strong><div style="font-size:12px;color:var(--text-muted)">${escapeHtml(r.candidate_email || r.parsed_email || '')}</div></td>
            <td style="font-size:13px;color:var(--text-secondary)">${escapeHtml(r.file_name || '—')}</td>
            <td><div class="chip-group" style="margin:0;gap:4px">${chips || `<span style="color:var(--text-muted);font-size:12px">—</span>`}${extra}</div></td>
            <td style="font-size:12.5px;color:var(--text-muted)">${formatDateTime(r.created_at)}</td>
            <td>${resumeBadge(r.upload_status)}</td>
            <td style="text-align:right"><button type="button" class="btn btn-sm btn-secondary" data-resume-inspect="${escapeHtml(r.candidate_id || '')}" data-resume-email="${escapeHtml(r.candidate_email || r.parsed_email || '')}" data-resume-name="${escapeHtml(r.candidate_name || r.parsed_name || 'Candidate')}">Inspect Profile</button></td>
          </tr>
        `;
      }).join('');
      tbody.querySelectorAll('button[data-resume-inspect]').forEach(btn => {
        btn.addEventListener('click', () => openCandidateProfileByIdOrEmail(btn.dataset.resumeInspect, btn.dataset.resumeEmail, btn.dataset.resumeName));
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load resume records.</td></tr>`;
    }
  }
  document.getElementById('hrRefreshResumesBtn')?.addEventListener('click', loadResumes);

  // ── 4. AI CANDIDATE MATCHING & SKILL GAP (TOP 10) ───────────────────────────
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
    setText('jdFileExt', lower.split('.').pop().toUpperCase());
    setText('jdFileName', file.name);
    setText('jdFileSize', formatBytes(file.size));
    const chip = document.getElementById('jdFileChip');
    if (chip) chip.hidden = false;
    setMatchingStatus(`Attached "${file.name}". Click "Parse Job Description" or "Parse & Match All Candidates".`);
  }

  const jdFileInput = document.getElementById('jdFileInput');
  jdFileInput?.addEventListener('change', (e) => {
    if (e.target.files?.[0]) handleSelectedJdFile(e.target.files[0]);
  });
  document.getElementById('jdFileRemoveBtn')?.addEventListener('click', () => handleSelectedJdFile(null));

  function renderParsedJd(job) {
    if (!job) return;
    const contentEl = document.getElementById('parsedJdContent');
    if (contentEl) contentEl.hidden = false;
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
    if (reqEl) {
      reqEl.innerHTML = reqSkills.length
        ? reqSkills.map(s => `<span class="parsed-skill-tag">${escapeHtml(s)}</span>`).join('')
        : `<span style="color:var(--text-muted);font-size:12.5px">No required skills detected.</span>`;
    }
    const prefWrap = document.getElementById('parsedJdPreferredWrap');
    const prefEl = document.getElementById('parsedJdPreferred');
    const prefSkills = job.preferred_skills || [];
    if (prefWrap && prefEl) {
      prefWrap.hidden = !prefSkills.length;
      prefEl.innerHTML = prefSkills.map(s => `<span class="parsed-skill-tag">${escapeHtml(s)}</span>`).join('');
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
      return resp.job;
    }
    return null;
  }

  function renderMatchingResults(data) {
    const rawList = Array.isArray(data?.ranked_candidates) ? [...data.ranked_candidates] : [];
    rawList.sort((a, b) => Number(b.overall_score ?? b.matching_score ?? 0) - Number(a.overall_score ?? a.matching_score ?? 0));
    const list = rawList.slice(0, 10);
    const topCount = list.length;
    const topAvg = topCount
      ? (list.reduce((sum, item) => sum + Number(item.overall_score ?? item.matching_score ?? 0), 0) / topCount).toFixed(1)
      : '0.0';
    const topStrong = list.filter(item => Number(item.overall_score ?? item.matching_score ?? 0) >= 80).length;

    latestMatchPayload = {
      ...data,
      ranked_candidates: list,
      skill_gap_reports: list.map(i => i.skill_gap_report).filter(Boolean),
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
    if (!body) return;
    if (!list.length) {
      body.innerHTML = `<div style="text-align:center;padding:28px;color:var(--text-muted)">No registered candidates found.</div>`;
      return;
    }

    body.innerHTML = list.map((c, idx) => {
      const rank = idx + 1;
      const numScore = Number(c.overall_score ?? c.matching_score ?? 0);
      const fitLabel = c.fit_label || (numScore >= 80 ? 'Strong Fit' : (numScore >= 60 ? 'Moderate Fit' : 'Low Fit'));
      const fitCls = numScore >= 80 ? 'fit-strong' : (numScore >= 60 ? 'fit-moderate' : 'fit-low');
      const candName = c.name || c.candidate_name || c.Candidate || '—';
      const candEmail = c.email || c.candidate_email || '';
      const expYrs = Number(c.years_of_experience ?? c.experience_years_estimated ?? 0);
      const matched = c.matched_skills || c['Matched Skills'] || [];
      const missing = c.missing_skills || c['Missing Skills'] || [];
      return `
        <div class="leaderboard-row">
          <div class="lb-rank">#${rank}</div>
          <div>
            <div class="lb-name">${escapeHtml(candName)}</div>
            <div class="lb-sub">${escapeHtml(candEmail)} • ${escapeHtml(String(expYrs))} yrs exp</div>
          </div>
          <div>
            <div class="lb-score-val">${numScore.toFixed(1)}%</div>
            <span class="lb-fit-label ${fitCls}">${escapeHtml(fitLabel)}</span>
          </div>
          <div class="lb-pills-grid">
            <span class="metric-pill pill-sem">SEM: ${Number(c.semantic_score ?? 0).toFixed(1)}%</span>
            <span class="metric-pill pill-skill">SKILL: ${Number(c.skill_score ?? 0).toFixed(1)}%</span>
            <span class="metric-pill pill-slate">EXP: ${Math.round(Number(c.experience_score ?? 0))}%</span>
            <span class="metric-pill pill-slate">EDU: ${Math.round(Number(c.education_score ?? 0))}%</span>
          </div>
          <div class="lb-skills-wrap">
            ${matched.map(s => `<span class="skill-tag-match">&#x2713; ${escapeHtml(s)}</span>`).join('')}
            ${missing.map(s => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(s)}</span>`).join('')}
          </div>
          <div>
            <button type="button" class="lb-action-btn" data-open-sg="${escapeHtml(c.candidate_id)}">View Skill Gap Report</button>
          </div>
        </div>
      `;
    }).join('');

    body.querySelectorAll('button[data-open-sg]').forEach(btn => {
      btn.addEventListener('click', () => openSkillGapModal(btn.dataset.openSg));
    });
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
      const cleanJson = {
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
          <div class="detail-info-item"><span>Match Score</span><strong class="mono">${escapeHtml(String(report['Match Score'] ?? 0))}%</strong></div>
        </div>
        <div style="margin-bottom:14px">
          <span class="score-pill mono">Skill ${escapeHtml(String(details.skill_score ?? '—'))}%</span>
          <span class="score-pill mono">Semantic ${escapeHtml(String(details.semantic_score ?? '—'))}%</span>
          <span class="score-pill mono">Experience ${escapeHtml(String(details.experience_score ?? '—'))}%</span>
          <span class="score-pill mono">Education ${escapeHtml(String(details.education_score ?? '—'))}%</span>
        </div>
        <div class="card">
          <div class="card-head"><h3>Matched Skills (${matched.length})</h3></div>
          ${matched.length ? `<div class="chip-group">${matched.map(s => `<span class="skill-tag-match">&#x2713; ${escapeHtml(s)}</span>`).join('')}</div>` : `<p style="color:var(--text-muted);font-size:13.5px;margin:0">No required JD skills matched yet.</p>`}
        </div>
        <div class="card">
          <div class="card-head"><h3>Missing Skills (${missing.length})</h3></div>
          ${missing.length ? `<div class="chip-group">${missing.map(s => `<span class="skill-tag-miss">&#x2717; ${escapeHtml(s)}</span>`).join('')}</div>` : `<p style="color:var(--success);font-size:13.5px;margin:0">Zero missing skills.</p>`}
        </div>
        <div class="card">
          <div class="card-head"><h3>AI Learning Path</h3></div>
          ${Object.keys(recs).length
            ? Object.entries(recs).map(([skill, course]) => `<div class="rec-item"><span class="rec-skill">${escapeHtml(skill)}</span><span class="rec-course">${escapeHtml(course)}</span></div>`).join('')
            : `<p style="color:var(--text-muted);font-size:13.5px;margin:0">No upskilling recommendations needed.</p>`}
        </div>
        <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:12px">
          <button type="button" class="btn-secondary btn-sm" id="printSkillGapBtn">Print Report</button>
          <button type="button" class="btn btn-sm" id="downloadSkillGapJsonBtn">Download JSON</button>
        </div>
      `;
      document.getElementById('downloadSkillGapJsonBtn')?.addEventListener('click', () => {
        const slug = (report.Candidate || 'candidate').toLowerCase().replace(/[^a-z0-9]+/g, '-');
        downloadJsonFile(`skill-gap-${slug}.json`, cleanJson);
      });
      document.getElementById('printSkillGapBtn')?.addEventListener('click', () => window.print());
    } catch (err) {
      skillGapModalBody.innerHTML = `<p style="color:var(--danger);text-align:center;padding:32px">${escapeHtml(err.message || 'Failed to load skill gap report.')}</p>`;
    }
  }

  document.getElementById('loadSampleJdBtn')?.addEventListener('click', () => {
    const roleEl = document.getElementById('jdRoleInput');
    const textEl = document.getElementById('jdTextInput');
    if (roleEl) roleEl.value = 'Data Scientist';
    if (textEl) textEl.value = SAMPLE_JD_TEXT;
    setMatchingStatus('Loaded sample Data Scientist JD. Click "Parse Job Description" or "Parse & Match All Candidates".');
  });
  document.getElementById('parseJdBtn')?.addEventListener('click', () => parseCurrentJd().catch(e => setMatchingStatus(e.message, true)));
  document.getElementById('runMatchingBtn')?.addEventListener('click', async () => {
    const parseBtn = document.getElementById('parseJdBtn');
    const matchBtn = document.getElementById('runMatchingBtn');
    try {
      if (parseBtn) parseBtn.disabled = true;
      if (matchBtn) matchBtn.disabled = true;
      const file = selectedJdFile || jdFileInput?.files?.[0] || null;
      if (file) await parseCurrentJd();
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
      const shownCount = (latestMatchPayload?.ranked_candidates || []).length;
      setMatchingStatus(`Ranked ${shownCount} candidate(s) with 100% Skill Gap Reports generated.`);
    } catch (err) {
      setMatchingStatus(err.message || 'Matching failed.', true);
    } finally {
      if (parseBtn) parseBtn.disabled = false;
      if (matchBtn) matchBtn.disabled = false;
    }
  });
  document.getElementById('exportAllReportsBtn')?.addEventListener('click', () => {
    if (latestMatchPayload?.skill_gap_reports) {
      downloadJsonFile('all-candidate-skill-gap-reports.json', latestMatchPayload.skill_gap_reports);
    }
  });

  // ── 5. VOICE SCREENING (MEDIARECORDER + WAV/WEBM + SCORING) ─────────────────
  function setVoiceMsg(text, isError = false) {
    const el = document.getElementById('voiceStatusMsg');
    if (!el) return;
    el.textContent = text || '';
    el.className = text ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
  }

  async function loadVoiceCandidateDropdown() {
    const sel = document.getElementById('voiceCandidateSelect');
    if (!sel) return;
    if (!allCandidatesCache.length) {
      await loadCandidates('');
    }
    const current = sel.value;
    const opts = ['<option value="">Custom / Unregistered Candidate…</option>'].concat(
      allCandidatesCache.map(c => `<option value="${escapeHtml(c.id)}" data-email="${escapeHtml(c.email)}">${escapeHtml(c.full_name || c.email)} (${escapeHtml(c.email)})</option>`)
    );
    sel.innerHTML = opts.join('');
    if (current) sel.value = current;
  }

  document.getElementById('voiceCandidateSelect')?.addEventListener('change', (e) => {
    const opt = e.target.selectedOptions?.[0];
    const emailEl = document.getElementById('voiceCandidateEmail');
    if (opt && opt.dataset.email && emailEl) {
      emailEl.value = opt.dataset.email;
    }
  });

  function encodeWavFromAudioBuffer(audioBuffer) {
    const sampleRate = audioBuffer.sampleRate || 16000;
    const channelData = audioBuffer.getChannelData(0);
    const pcm16 = new Int16Array(channelData.length);
    for (let i = 0; i < channelData.length; i += 1) {
      const s = Math.max(-1, Math.min(1, channelData[i]));
      pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const buffer = new ArrayBuffer(44 + pcm16.length * 2);
    const view = new DataView(buffer);
    const writeStr = (off, str) => {
      for (let i = 0; i < str.length; i += 1) view.setUint8(off + i, str.charCodeAt(i));
    };
    writeStr(0, 'RIFF');
    view.setUint32(4, 36 + pcm16.length * 2, true);
    writeStr(8, 'WAVE');
    writeStr(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, 'data');
    view.setUint32(40, pcm16.length * 2, true);
    for (let i = 0; i < pcm16.length; i += 1) {
      view.setInt16(44 + i * 2, pcm16[i], true);
    }
    return new Blob([buffer], { type: 'audio/wav' });
  }

  async function convertBlobToWavOrKeep(rawBlob) {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return { blob: rawBlob, name: 'voice_answer.webm' };
      const ctx = new AudioCtx();
      const ab = await rawBlob.arrayBuffer();
      const decoded = await ctx.decodeAudioData(ab);
      await ctx.close();
      return { blob: encodeWavFromAudioBuffer(decoded), name: 'voice_answer.wav' };
    } catch {
      return { blob: rawBlob, name: 'voice_answer.webm' };
    }
  }

  function showAudioPreview(blob) {
    const audioEl = document.getElementById('voiceAudioPreview');
    if (!audioEl || !blob) return;
    if (audioEl.src && audioEl.src.startsWith('blob:')) URL.revokeObjectURL(audioEl.src);
    audioEl.src = URL.createObjectURL(blob);
    audioEl.hidden = false;
  }

  document.getElementById('voiceStartRecBtn')?.addEventListener('click', async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setVoiceMsg('Browser microphone recording is not supported here. Upload a .wav/.webm audio file instead.', true);
      return;
    }
    try {
      activeMediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      recordedChunks = [];
      activeMediaRecorder = new MediaRecorder(activeMediaStream);
      activeMediaRecorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) recordedChunks.push(ev.data);
      };
      activeMediaRecorder.onstop = async () => {
        const raw = new Blob(recordedChunks, { type: activeMediaRecorder.mimeType || 'audio/webm' });
        const converted = await convertBlobToWavOrKeep(raw);
        recordedAudioBlob = converted.blob;
        recordedAudioFilename = converted.name;
        showAudioPreview(recordedAudioBlob);
        setText('voiceRecStatus', `Captured ${recordedAudioFilename} (${formatBytes(recordedAudioBlob.size)})`);
      };
      activeMediaRecorder.start();

      // Optional live Web Speech caption assistant if available
      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (SpeechRec) {
        try {
          activeSpeechRec = new SpeechRec();
          activeSpeechRec.continuous = true;
          activeSpeechRec.interimResults = false;
          activeSpeechRec.lang = 'en-US';
          activeSpeechRec.onresult = (ev) => {
            const box = document.getElementById('voiceTranscriptInput');
            if (!box) return;
            const appended = Array.from(ev.results).map(r => r[0]?.transcript || '').join(' ').trim();
            if (appended) box.value = appended;
          };
          activeSpeechRec.start();
        } catch {
          activeSpeechRec = null;
        }
      }

      document.getElementById('voiceRecDot')?.classList.add('recording');
      document.getElementById('voiceStartRecBtn').disabled = true;
      document.getElementById('voiceStopRecBtn').disabled = false;
      setText('voiceRecStatus', 'Recording microphone… Speak clearly into your mic.');
      setVoiceMsg('');
    } catch (err) {
      setVoiceMsg(`Microphone access denied or unavailable: ${err.message}`, true);
    }
  });

  document.getElementById('voiceStopRecBtn')?.addEventListener('click', () => {
    try {
      if (activeMediaRecorder && activeMediaRecorder.state !== 'inactive') {
        activeMediaRecorder.stop();
      }
      if (activeMediaStream) {
        activeMediaStream.getTracks().forEach(t => t.stop());
        activeMediaStream = null;
      }
      if (activeSpeechRec) {
        try { activeSpeechRec.stop(); } catch { /* ignore */ }
        activeSpeechRec = null;
      }
    } finally {
      document.getElementById('voiceRecDot')?.classList.remove('recording');
      document.getElementById('voiceStartRecBtn').disabled = false;
      document.getElementById('voiceStopRecBtn').disabled = true;
    }
  });

  document.getElementById('voiceAudioFileInput')?.addEventListener('change', (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    recordedAudioBlob = f;
    recordedAudioFilename = f.name;
    showAudioPreview(f);
    setText('voiceRecStatus', `Selected file: ${f.name} (${formatBytes(f.size)})`);
    setVoiceMsg('');
  });

  document.getElementById('voiceEvaluateBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('voiceEvaluateBtn');
    const candId = document.getElementById('voiceCandidateSelect')?.value || '';
    const candEmail = (document.getElementById('voiceCandidateEmail')?.value || '').trim();
    const role = (document.getElementById('voiceRoleInput')?.value || 'General').trim();
    const keywords = (document.getElementById('voiceKeywordsInput')?.value || '').trim();
    const resumeScore = (document.getElementById('voiceResumeScoreInput')?.value || '').trim();
    const transcriptHint = (document.getElementById('voiceTranscriptInput')?.value || '').trim();

    if (!recordedAudioBlob && !transcriptHint) {
      setVoiceMsg('Record audio, upload a .wav/.webm file, or provide a transcript first.', true);
      return;
    }

    btn.disabled = true;
    setVoiceMsg('Transcribing & scoring voice screening…');
    try {
      const fd = new FormData();
      if (recordedAudioBlob) fd.append('file', recordedAudioBlob, recordedAudioFilename);
      if (candId) fd.append('candidate_id', candId);
      if (candEmail) fd.append('candidate_email', candEmail);
      fd.append('role', role);
      fd.append('expected_keywords', keywords);
      if (resumeScore) fd.append('resume_score', resumeScore);
      if (transcriptHint) fd.append('transcript_hint', transcriptHint);

      const res = await apiFetch('/api/voice/screen', { method: 'POST', body: fd });
      const card = document.getElementById('voiceResultCard');
      if (card) card.hidden = false;
      setText('vrVoiceScore', `${Number(res.voice_score || 0).toFixed(1)}%`);
      setText('vrResumeScore', `${Number(res.resume_score || 0).toFixed(1)}%`);
      setText('vrFinalScore', `${Number(res.final_score || 0).toFixed(1)}%`);
      setText('vrWordCount', `${res.word_count || 0} words`);
      setText('vrFluencyBonus', `+${Number(res.fluency_bonus || 0).toFixed(0)} fluency bonus`);
      setText('vrTranscriptText', res.transcript || '—');

      const chipsEl = document.getElementById('vrKeywordsChips');
      if (chipsEl) {
        const mHtml = (res.matched_keywords || []).map(k => `<span class="skill-tag-match">&#x2713; ${escapeHtml(k)}</span>`).join('');
        const xHtml = (res.missing_keywords || []).map(k => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(k)}</span>`).join('');
        chipsEl.innerHTML = mHtml + xHtml;
      }

      setVoiceMsg(`Saved (${res.engine}): Voice ${res.voice_score}% • Final Score ${res.final_score}%`);
      loadVoiceScreenings();
      loaded.dashboard = false;
    } catch (err) {
      setVoiceMsg(err.message || 'Voice screening failed.', true);
    } finally {
      btn.disabled = false;
    }
  });

  async function loadVoiceScreenings() {
    const tbody = document.getElementById('voiceScreeningsTbody');
    if (!tbody) return;
    try {
      const data = await apiFetch('/api/voice/screenings');
      const rows = data.screenings || [];
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:24px;color:var(--text-muted)">No voice screenings recorded yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = rows.map(r => {
        const matched = (r.matched_keywords || []).map(k => `<span class="skill-tag-match">&#x2713; ${escapeHtml(k)}</span>`).join('');
        return `
          <tr>
            <td><strong>${escapeHtml(r.candidate_name || 'Candidate')}</strong><div style="font-size:12px;color:var(--text-muted)">${escapeHtml(r.candidate_email || '—')}</div></td>
            <td>${escapeHtml(r.job_role || '—')}</td>
            <td class="mono">${r.word_count}</td>
            <td class="mono"><strong>${Number(r.voice_score || 0).toFixed(1)}%</strong></td>
            <td class="mono">${Number(r.resume_score || 0).toFixed(1)}%</td>
            <td class="mono" style="color:var(--primary);font-weight:700">${Number(r.final_score || 0).toFixed(1)}%</td>
            <td><div class="chip-group" style="margin:0;gap:4px">${matched || '<span style="font-size:12px;color:var(--text-muted)">—</span>'}</div></td>
            <td style="font-size:12px;color:var(--text-muted);white-space:nowrap">${formatDateTime(r.created_at)}</td>
          </tr>
        `;
      }).join('');
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:24px;color:var(--danger)">Failed to load voice screenings.</td></tr>`;
    }
  }
  document.getElementById('refreshVoiceScreeningsBtn')?.addEventListener('click', loadVoiceScreenings);

  // ── 7. PIPELINE, SKILL-GAP & ATS ANALYTICS ─────────────────────────────────
  async function loadAnalytics() {
    try {
      const data = await apiFetch('/api/admin/analytics');
      const s = data.summary || {};
      const funnel = data.funnel || [];
      const skillTrends = data.skill_gap_trends || [];
      const roleDiffRows = data.interview_by_role_difficulty || [];
      const atsRows = data.ats_connector_breakdown || [];

      setText('anPoolTotal', String(s.total_candidates ?? 0));
      setText('anPoolSplit', `${s.direct_candidates ?? 0} direct • ${s.ats_imported_candidates ?? 0} ATS-imported`);

      const evalCount = Number(s.ai_evaluated_count || 0);
      setText('anMatchQualRate', evalCount ? `${Number(s.qualification_rate || 0).toFixed(1)}%` : '—');
      setText('anMatchQualSub', evalCount ? `${s.strong_fit_count ?? 0} Strong • ${s.moderate_fit_count ?? 0} Moderate (of ${evalCount})` : 'Run AI Candidate Matching to compute');

      setText('anInterviewsTotal', `${s.total_interviews ?? 0} (${Number(s.avg_interview_score || 0).toFixed(1)}%)`);
      setText('anInterviewAvgSub', `Tech ${Number(s.avg_technical_score || 0).toFixed(1)}% • Clarity ${Number(s.avg_clarity_score || 0).toFixed(1)}%`);

      setText('anAtsUpdatesPushed', `${s.ats_updates_pushed ?? 0} / ${s.voice_screenings_count ?? 0}`);
      setText('anAtsUpdatesSub', `${s.selected_count ?? 0} Selected • ${s.hold_count ?? 0} Hold • Voice avg ${Number(s.avg_voice_score || 0).toFixed(1)}%`);
      setText('anSelectionSplitBadge', `${s.selected_count ?? 0} Selected · ${s.hold_count ?? 0} Hold`);

      const funnelEl = document.getElementById('anFunnelBars');
      if (funnelEl) {
        const stageColors = [
          'background:#2563EB', 'background:#0284C7', 'background:#4F46E5',
          'background:#7C3AED', 'background:#16A34A', 'background:#D97706',
        ];
        funnelEl.innerHTML = funnel.map((item, idx) => `
          <div class="chart-bar-row">
            <div class="chart-bar-head">
              <span>${escapeHtml(item.stage)}</span>
              <span class="mono">${escapeHtml(String(item.count))} (${Number(item.pct || 0).toFixed(1)}%)</span>
            </div>
            <div class="chart-bar-track">
              <div class="chart-bar-fill" style="width:${Math.min(100, Math.max(0, Number(item.pct || 0)))}%;${stageColors[idx % stageColors.length]}"></div>
            </div>
          </div>
        `).join('');
      }

      const trendEl = document.getElementById('anSkillGapTrends');
      if (trendEl) {
        trendEl.innerHTML = skillTrends.length
          ? skillTrends.map(t => `
            <div class="chart-bar-row">
              <div class="chart-bar-head">
                <span>${escapeHtml(t.skill)}</span>
                <span class="mono">${t.missing_count} missing (${Number(t.affected_pct || 0).toFixed(1)}%)</span>
              </div>
              <div class="chart-bar-track">
                <div class="chart-bar-fill" style="width:${Math.min(100, Math.max(6, Number(t.affected_pct || 0)))}%;background:#D97706"></div>
              </div>
            </div>
          `).join('')
          : `<p style="font-size:13px;color:var(--text-muted);margin:0">Run AI Candidate Matching or complete interviews to compute top skill-gap trends.</p>`;
      }

      const roleTbody = document.getElementById('anRoleDiffTbody');
      if (roleTbody) {
        roleTbody.innerHTML = !roleDiffRows.length
          ? `<tr><td colspan="5" style="text-align:center;padding:24px;color:var(--text-muted)">No completed interviews recorded yet.</td></tr>`
          : roleDiffRows.map(r => `
            <tr>
              <td><strong>${escapeHtml(r.role)}</strong><div><span class="badge badge-muted" style="margin-top:3px">${escapeHtml(r.difficulty)}</span></div></td>
              <td class="mono">${r.count}</td>
              <td class="mono" style="font-weight:700;color:${r.avg_score >= 70 ? '#15803D' : '#B45309'}">${Number(r.avg_score).toFixed(1)}%</td>
              <td class="mono" style="font-size:12px;color:#475569">${Number(r.avg_technical).toFixed(0)}% / ${Number(r.avg_clarity).toFixed(0)}% / ${Number(r.avg_completeness).toFixed(0)}%</td>
              <td><span class="badge badge-ok">${r.selected_count} Sel</span> <span class="badge badge-warn">${r.hold_count} Hold</span></td>
            </tr>
          `).join('');
      }

      const atsTbody = document.getElementById('anAtsConnectorTbody');
      if (atsTbody) {
        atsTbody.innerHTML = atsRows.map(a => `
          <tr>
            <td><strong>${escapeHtml(a.display_name)}</strong></td>
            <td><span class="badge ${a.mode === 'Live API' ? 'badge-ok' : 'badge-admin'}">${escapeHtml(a.mode)}</span></td>
            <td class="mono">${a.candidate_sync_count}</td>
            <td class="mono">${a.interview_update_count}</td>
            <td class="mono" style="font-weight:700">${a.total_events}</td>
          </tr>
        `).join('');
      }
    } catch (err) {
      console.error('Analytics load failed:', err);
    }
  }
  document.getElementById('refreshAnalyticsBtn')?.addEventListener('click', loadAnalytics);

  document.getElementById('anSyncAllAtsBtn')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const msgEl = document.getElementById('anAtsSyncMsg');
    btn.disabled = true;
    btn.textContent = 'Syncing…';
    try {
      const res = await apiFetch('/api/ats/sync/all', { method: 'POST' });
      if (msgEl) {
        msgEl.textContent = `Synced ${res.total_fetched} ATS records (${res.total_imported} newly imported).`;
        msgEl.className = 'msg msg-ok';
      }
      await loadAnalytics();
    } catch (err) {
      if (msgEl) {
        msgEl.textContent = err.message || 'ATS sync failed.';
        msgEl.className = 'msg msg-error';
      }
    } finally {
      btn.disabled = false;
      btn.textContent = 'Sync All ATS';
    }
  });

  // ── 8. FEEDBACK / UAT ───────────────────────────────────────────────────────
  function renderStarSelector(rating) {
    selectedFeedbackRating = Math.max(1, Math.min(5, Number(rating) || 5));
    document.querySelectorAll('#fbStarGroup .star-btn').forEach(btn => {
      const starVal = Number(btn.dataset.star);
      btn.classList.toggle('active', starVal <= selectedFeedbackRating);
    });
    setText('fbSelectedRatingLabel', `${selectedFeedbackRating} / 5 Star${selectedFeedbackRating === 1 ? '' : 's'}`);
  }

  document.querySelectorAll('#fbStarGroup .star-btn').forEach(btn => {
    btn.addEventListener('click', () => renderStarSelector(Number(btn.dataset.star)));
  });

  function renderFeedbackSummary(summary) {
    const pct = Number(summary?.satisfaction_pct || 0);
    const avg = Number(summary?.avg_rating || 0);
    const total = Number(summary?.total_responses || 0);
    const met = Boolean(summary?.target_met);

    setText('fbSatisfactionPct', `${pct.toFixed(1)}%`);
    setText('fbAvgRating', `${avg.toFixed(2)} / 5`);
    setText('fbTotalResponses', String(total));

    const fill = document.getElementById('fbProgressFill');
    if (fill) {
      fill.style.width = `${Math.min(100, Math.max(0, pct))}%`;
      fill.style.background = met ? '#16A34A' : (pct >= 70 ? '#2563EB' : '#D97706');
    }

    const badge = document.getElementById('fbTargetBadge');
    if (badge) {
      badge.textContent = total ? (met ? 'TARGET MET (≥85%)' : `BELOW TARGET (${pct.toFixed(1)}% / 85%)`) : 'TARGET ≥85%';
    }
    setText(
      'fbTargetStatusText',
      total
        ? (met ? `Exceeds 85.0% Milestone 4 target (${pct.toFixed(1)}%)` : `${(85.0 - pct).toFixed(1)}% away from 85.0% target`)
        : 'Milestone 4 target: ≥85.0%'
    );

    const listEl = document.getElementById('fbRecentList');
    const items = summary?.recent_feedback || [];
    if (listEl) {
      listEl.innerHTML = items.length
        ? items.map(item => `
          <div class="activity-item">
            <div style="min-width:0">
              <strong style="display:block;font-size:13.5px">${'★'.repeat(Number(item.rating || 0))}${'☆'.repeat(Math.max(0, 5 - Number(item.rating || 0)))} · ${escapeHtml(item.module || 'Overall Platform')}</strong>
              <div style="font-size:12.5px;color:var(--text-muted)">${escapeHtml(item.comment || 'No comment added')}</div>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-shrink:0">
              <span class="badge badge-muted">${escapeHtml(item.user_role || 'user')}</span>
              <span>${formatDateTime(item.created_at)}</span>
            </div>
          </div>
        `).join('')
        : `<div class="empty-state" style="padding:24px"><p style="margin:0">No UAT feedback submitted yet.</p></div>`;
    }
  }

  async function loadFeedbackSummary() {
    try {
      const summary = await apiFetch('/api/feedback/summary');
      renderFeedbackSummary(summary);
    } catch (err) {
      console.error('Feedback summary failed:', err);
    }
  }

  document.getElementById('fbRefreshBtn')?.addEventListener('click', loadFeedbackSummary);

  document.getElementById('fbSubmitBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('fbSubmitBtn');
    const msgEl = document.getElementById('fbSubmitMsg');
    const moduleVal = document.getElementById('fbModuleSelect')?.value || 'Overall Platform';
    const commentVal = (document.getElementById('fbCommentInput')?.value || '').trim();
    btn.disabled = true;
    try {
      const res = await apiFetch('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          rating: selectedFeedbackRating,
          comment: commentVal,
          module: moduleVal,
        }),
      });
      if (document.getElementById('fbCommentInput')) document.getElementById('fbCommentInput').value = '';
      if (res.summary) renderFeedbackSummary(res.summary);
      if (msgEl) {
        msgEl.textContent = `Submitted ${selectedFeedbackRating}/5 rating! Satisfaction is now ${Number(res.summary?.satisfaction_pct || 0).toFixed(1)}%.`;
        msgEl.className = 'msg msg-ok';
      }
      loaded.dashboard = false;
    } catch (err) {
      if (msgEl) {
        msgEl.textContent = err.message || 'Failed to submit feedback.';
        msgEl.className = 'msg msg-error';
      }
    } finally {
      btn.disabled = false;
    }
  });

  // ── LOGOUT & BOOTSTRAP GUARD ────────────────────────────────────────────────
  hrLogoutBtn?.addEventListener('click', () => signOut());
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
    if (!session || !session.user || session.user.role !== 'hr_manager') {
      clearToken();
      window.location.replace('login.html');
      return;
    }

    const user = session.user;
    setText('sidebarHrAvatar', getInitials(user.full_name, user.email));
    setText('sidebarHrName', user.full_name || 'HR Manager');

    hrApp.hidden = false;
    applySidebarState();

    const hash = window.location.hash.replace('#', '');
    navigateTo(resolveHrPage(hash));
  }

  bootstrap();
})();
