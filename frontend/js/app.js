const SIDEBAR_STATE_KEY = 'rc_sidebar_collapsed';
const PAGE_TITLES = {
  dashboard:         'Dashboard',
  resume:            'Resume Upload',
  applications:      'Applications / Status',
  'voice-screening': 'Voice Screening',
  'interview-sim':   'AI Interview Simulator',
  feedback:          'Feedback / UAT',
  settings:          'Settings',
};

const appRoot = document.getElementById('candidateApp');
const sidebar = document.getElementById('sidebar');
const sidebarOverlay = document.getElementById('sidebarOverlay');
const collapseSidebarBtn = document.getElementById('collapseSidebarBtn');
const mobileMenuBtn = document.getElementById('mobileMenuBtn');
const topbarPageTitle = document.getElementById('topbarPageTitle');
const navItems = Array.from(document.querySelectorAll('.nav-item[data-page]'));
const pageSections = {
  dashboard:         document.getElementById('view-dashboard'),
  resume:            document.getElementById('view-resume'),
  applications:      document.getElementById('view-applications'),
  'voice-screening': document.getElementById('view-voice-screening'),
  'interview-sim':   document.getElementById('view-interview-sim'),
  feedback:          document.getElementById('view-feedback'),
  settings:          document.getElementById('view-settings'),
};

let currentUser = null;

function formatDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

function formatMemberSince(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' });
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
  const source = (name || email || 'C').trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return source.slice(0, 2).toUpperCase();
}

function setStatus(el, message, isError = false) {
  el.textContent = message || '';
  el.className = message ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
}

function closeMobileMenu() {
  sidebar.classList.remove('mobile-open');
  sidebarOverlay.classList.remove('open');
}

function toggleMobileMenu() {
  const willOpen = !sidebar.classList.contains('mobile-open');
  sidebar.classList.toggle('mobile-open', willOpen);
  sidebarOverlay.classList.toggle('open', willOpen);
}

function applySidebarCollapseState() {
  const collapsed = localStorage.getItem(SIDEBAR_STATE_KEY) === 'true';
  appRoot.classList.toggle('sidebar-collapsed', collapsed);
}

collapseSidebarBtn.addEventListener('click', () => {
  const next = !appRoot.classList.contains('sidebar-collapsed');
  appRoot.classList.toggle('sidebar-collapsed', next);
  localStorage.setItem(SIDEBAR_STATE_KEY, String(next));
});

mobileMenuBtn.addEventListener('click', toggleMobileMenu);
sidebarOverlay.addEventListener('click', closeMobileMenu);

function resolveCandidatePage(raw) {
  if (raw === 'resume-upload') return 'resume';
  if (raw === 'interview') return 'interview-sim';
  if (raw === 'profile' || raw === 'my-profile') return 'dashboard';
  return pageSections[raw] ? raw : 'dashboard';
}

function navigateTo(page) {
  const target = resolveCandidatePage(page);
  Object.entries(pageSections).forEach(([key, el]) => {
    if (el) el.hidden = key !== target;
  });
  navItems.forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.page === target);
  });
  topbarPageTitle.textContent = PAGE_TITLES[target] || 'Dashboard';
  if (window.location.hash !== `#${target}`) {
    history.replaceState(null, '', `#${target}`);
  }
  window.scrollTo({ top: 0, behavior: 'auto' });
  closeMobileMenu();
  if (target === 'applications' && window.loadCandidateApplicationsTab) {
    window.loadCandidateApplicationsTab();
  }
  if (target === 'voice-screening' && window.loadCandidateVoiceTab) {
    window.loadCandidateVoiceTab();
  }
  if (target === 'interview-sim' && window.loadCandidateInterviewTab) {
    window.loadCandidateInterviewTab();
  }
  if (target === 'feedback' && window.loadCandidateFeedbackTab) {
    window.loadCandidateFeedbackTab();
  }
}

navItems.forEach((btn) => {
  btn.addEventListener('click', () => navigateTo(btn.dataset.page));
});

document.querySelectorAll('[data-nav]').forEach((btn) => {
  btn.addEventListener('click', () => navigateTo(btn.dataset.nav));
});

window.addEventListener('hashchange', () => {
  const hash = window.location.hash.replace('#', '');
  navigateTo(resolveCandidatePage(hash));
});

['sidebarLogoutBtn', 'settingsLogoutBtn'].forEach((id) => {
  document.getElementById(id)?.addEventListener('click', signOut);
});

function updateHeaderAndSettings(user) {
  const merged = { ...(currentUser || {}), ...(user || {}) };
  currentUser = merged;
  const displayName = merged.full_name || merged.email;
  document.getElementById('topbarUserName').textContent = displayName;
  document.getElementById('topbarUserEmail').textContent = merged.email || '';
  document.getElementById('userAvatar').textContent = getInitials(merged.full_name, merged.email);
  const welcomeText = merged.full_name
    ? `Welcome back, ${merged.full_name}`
    : 'Welcome back';
  const welcomeEl = document.getElementById('welcomeHeading');
  if (welcomeEl) welcomeEl.textContent = welcomeText;
  const setFullNameEl = document.getElementById('setFullName');
  if (setFullNameEl) setFullNameEl.textContent = merged.full_name || '—';
  const setEmailEl = document.getElementById('setEmail');
  if (setEmailEl) setEmailEl.textContent = merged.email || '—';
  const setRoleEl = document.getElementById('setRole');
  if (setRoleEl) setRoleEl.textContent = merged.role || 'candidate';
  const setCreatedEl = document.getElementById('setCreatedAt');
  if (setCreatedEl) setCreatedEl.textContent = formatMemberSince(merged.created_at);
}

async function loadDashboard() {
  const data = await apiFetch('/api/candidate/dashboard');
  const prof = data.profile || {};
  const pct = prof.profile_completion ?? 0;
  updateHeaderAndSettings(prof);

  document.getElementById('dashCompletionBadge').textContent = `${pct}%`;
  document.getElementById('dashCompletionValue').textContent = `${pct}%`;
  document.getElementById('dashCompletionBar').style.width = `${pct}%`;

  const resumeBadge = document.getElementById('dashResumeBadge');
  const resumeStatusEl = document.getElementById('dashResumeStatus');
  const resumeMeta = document.getElementById('dashResumeMeta');
  if (data.latest_resume) {
    const ok = data.latest_resume.upload_status === 'parsed';
    resumeBadge.textContent = ok ? 'Parsed Successfully' : data.latest_resume.upload_status;
    resumeBadge.className = `badge ${ok ? 'badge-ok' : 'badge-warn'}`;
    resumeStatusEl.textContent = data.latest_resume.file_name;
    resumeMeta.textContent = `Updated ${formatDateTime(data.latest_resume.parsed_at || data.latest_resume.created_at)}`;
    if (data.latest_resume.parsed_data) {
      renderResumeExtractionCards(data.latest_resume.file_name, data.latest_resume.parsed_data);
    }
  } else {
    resumeBadge.textContent = 'Not Uploaded';
    resumeBadge.className = 'badge badge-muted';
    resumeStatusEl.textContent = 'No resume uploaded';
    resumeMeta.textContent = 'Upload a PDF or DOCX resume to extract your details.';
  }

  const c = data.counts || {};
  const skillsCnt = Number(c.skills || 0);
  const eduCnt = Number(c.education || 0);
  const expCnt = Number(c.experience || 0);
  const projCnt = Number(c.projects || 0);
  const certCnt = Number(c.certifications || 0);
  const totalItems = skillsCnt + eduCnt + expCnt + projCnt + certCnt;
  document.getElementById('dashSavedCount').textContent = String(totalItems);
  document.getElementById('dashSavedBreakdown').textContent =
    `${skillsCnt} skills · ${eduCnt} education · ${expCnt} experience · ${projCnt} projects · ${certCnt} certifications`;

  const actWrap = document.getElementById('dashActivityContainer');
  actWrap.innerHTML = '';
  const activity = data.recent_activity || [];
  if (!activity.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.style.cssText = 'display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;min-height:140px;padding:24px;gap:8px';
    empty.innerHTML = `
      <h3 style="margin:0">No recent activity yet</h3>
      <p style="margin:0 auto;max-width:460px;text-align:center">Upload your resume or complete your profile details to get started.</p>
    `;
    actWrap.appendChild(empty);
  } else {
    const list = document.createElement('div');
    list.className = 'activity-list';
    activity.forEach((item) => {
      const row = document.createElement('div');
      row.className = 'activity-item';
      const title = document.createElement('strong');
      title.style.fontWeight = '500';
      title.textContent = item.title;
      const time = document.createElement('span');
      time.textContent = formatDateTime(item.timestamp);
      row.append(title, time);
      list.appendChild(row);
    });
    actWrap.appendChild(list);
  }

  await loadPersonalRecommendations();
}

const ROADMAP_DONE_KEY = 'rc_candidate_roadmap_done';
let cachedRecommendedJobs = [];

function getRoadmapDoneMap() {
  try {
    return JSON.parse(localStorage.getItem(ROADMAP_DONE_KEY) || '{}');
  } catch {
    return {};
  }
}

function toggleRoadmapSkill(skill, done) {
  const map = getRoadmapDoneMap();
  map[skill] = Boolean(done);
  localStorage.setItem(ROADMAP_DONE_KEY, JSON.stringify(map));
}

function getDismissedRolesStorageKey() {
  const userKey = String(currentUser?.id || currentUser?.email || 'anon').trim().toLowerCase() || 'anon';
  return `rc_candidate_dismissed_roles_${userKey}`;
}

function normalizeRoleKey(role) {
  return String(role || '').trim().toLowerCase();
}

function getDismissedRolesSet() {
  try {
    const raw = JSON.parse(localStorage.getItem(getDismissedRolesStorageKey()) || '[]');
    if (!Array.isArray(raw)) return new Set();
    return new Set(raw.map(normalizeRoleKey).filter(Boolean));
  } catch {
    return new Set();
  }
}

function saveDismissedRolesSet(roleSet) {
  localStorage.setItem(getDismissedRolesStorageKey(), JSON.stringify(Array.from(roleSet)));
}

function renderRecommendedJobsView(jobs) {
  const wrap = document.getElementById('candidateRecommendationsWrap');
  if (!wrap) return;

  if (!jobs.length) {
    wrap.innerHTML = `<p style="color:var(--text-muted);margin:0">Upload a resume or add skills to unlock personalized job match insights.</p>`;
    return;
  }

  const dismissedSet = getDismissedRolesSet();
  const visibleJobs = jobs.filter(job => !dismissedSet.has(normalizeRoleKey(job.job_role)));
  const hiddenCount = jobs.length - visibleJobs.length;

  if (!visibleJobs.length) {
    wrap.innerHTML = `
      <div class="empty-state" style="display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:10px;padding:28px 20px">
        <h3 style="margin:0">All recommended role cards are dismissed</h3>
        <p style="margin:0 auto;max-width:460px;text-align:center">Restore the hidden role cards to review your skill gaps and AI Learning Roadmap.</p>
        <button type="button" class="btn-secondary btn-sm" id="restoreDismissedRolesBtn">Restore Roles</button>
      </div>
    `;
    document.getElementById('restoreDismissedRolesBtn')?.addEventListener('click', () => {
      saveDismissedRolesSet(new Set());
      renderRecommendedJobsView(cachedRecommendedJobs);
    });
    return;
  }

  const topJob = visibleJobs[0] || null;
  const cardsHtml = `
    <div class="grid-3" style="margin-bottom:16px">
      ${visibleJobs.map(job => {
        const pctVal = Number(job.match_score || 0);
        const barCls = pctVal >= 85 ? 'lb-score-high' : (pctVal >= 60 ? 'lb-score-mid' : 'lb-score-low');
        const matched = (job.matched_skills || []).slice(0, 4).map(s => `<span class="skill-tag-match">&#x2713; ${escapeHtml(s)}</span>`).join('');
        const missing = (job.missing_skills || []).slice(0, 3).map(s => `<span class="skill-tag-miss">&#x2717; ${escapeHtml(s)}</span>`).join('');
        return `
          <div class="entry-card" style="background:#fff;display:flex;flex-direction:column;justify-content:space-between;gap:10px">
            <div>
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
                <strong style="font-size:14.5px">${escapeHtml(job.job_role)}</strong>
                <span class="role-card-header-right">
                  <span class="mono ${barCls}" style="font-size:15px;font-weight:700">${pctVal.toFixed(1)}%</span>
                  <button type="button" class="role-card-dismiss-btn" data-dismiss-role="${escapeHtml(job.job_role)}" aria-label="Remove role card" title="Remove role card">&times;</button>
                </span>
              </div>
              <div class="progress-track"><div class="progress-fill" style="width:${Math.min(100, pctVal)}%;background:${pctVal >= 85 ? 'var(--success-bright)' : 'var(--primary)'}"></div></div>
            </div>
            <div>
              ${matched ? `<div style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;margin-bottom:4px">Matched</div><div class="chip-group" style="margin:0 0 8px;gap:4px">${matched}</div>` : ''}
              ${missing ? `<div style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;margin-bottom:4px">Skill Gaps</div><div class="chip-group" style="margin:0;gap:4px">${missing}</div>` : `<span class="badge badge-ok">All core skills matched</span>`}
            </div>
          </div>
        `;
      }).join('')}
    </div>
  `;

  const restoreBarHtml = hiddenCount > 0
    ? `<div style="display:flex;justify-content:flex-end;margin:-6px 0 12px"><button type="button" class="btn-secondary btn-sm" id="restoreDismissedRolesBtn">Restore Roles (${hiddenCount})</button></div>`
    : '';

  const recs = topJob?.recommendations || {};
  const doneMap = getRoadmapDoneMap();
  const roadmapEntries = Object.entries(recs);
  const roadmapHtml = roadmapEntries.length
    ? `
      <div style="border-top:1px solid var(--border);padding-top:14px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;flex-wrap:wrap;gap:8px">
          <strong style="font-size:14px">AI Learning Roadmap for ${escapeHtml(topJob.job_role)}</strong>
          <span class="badge badge-warn">${roadmapEntries.length} skill${roadmapEntries.length === 1 ? '' : 's'} to strengthen</span>
        </div>
        ${roadmapEntries.map(([sk, course]) => {
          const checked = doneMap[sk] ? 'checked' : '';
          return `
            <div class="roadmap-item">
              <label class="roadmap-check">
                <input type="checkbox" data-roadmap-skill="${escapeHtml(sk)}" ${checked}>
                <span class="rec-skill">${escapeHtml(sk)}</span>
              </label>
              <span class="rec-course">${escapeHtml(course)}</span>
            </div>
          `;
        }).join('')}
      </div>
    `
    : `<p style="color:var(--success);font-size:13.5px;margin:0">You cover 100% of core skills for ${escapeHtml(topJob?.job_role || 'your top role')}!</p>`;

  wrap.innerHTML = cardsHtml + restoreBarHtml + roadmapHtml;

  wrap.querySelectorAll('button[data-dismiss-role]').forEach(btn => {
    btn.addEventListener('click', (event) => {
      event.stopPropagation();
      event.preventDefault();
      const roleName = btn.dataset.dismissRole || '';
      const updated = getDismissedRolesSet();
      updated.add(normalizeRoleKey(roleName));
      saveDismissedRolesSet(updated);
      renderRecommendedJobsView(cachedRecommendedJobs);
    });
  });

  document.getElementById('restoreDismissedRolesBtn')?.addEventListener('click', (event) => {
    event.stopPropagation();
    saveDismissedRolesSet(new Set());
    renderRecommendedJobsView(cachedRecommendedJobs);
  });

  wrap.querySelectorAll('input[data-roadmap-skill]').forEach(cb => {
    cb.addEventListener('change', (e) => {
      toggleRoadmapSkill(e.target.dataset.roadmapSkill, e.target.checked);
    });
  });
}

async function loadPersonalRecommendations() {
  const wrap = document.getElementById('candidateRecommendationsWrap');
  const roleBadge = document.getElementById('heroTargetRoleBadge');
  if (!wrap) return;

  try {
    const data = await apiFetch('/api/candidate/recommendations');
    const targetRoleLabel = `Target Role: ${data.target_role || 'Software & AI Engineer'}`;
    if (roleBadge) roleBadge.textContent = targetRoleLabel;

    cachedRecommendedJobs = data.recommended_jobs || [];
    renderRecommendedJobsView(cachedRecommendedJobs);
  } catch (err) {
    wrap.innerHTML = `<p style="color:var(--text-muted);margin:0">Personal insights unavailable right now.</p>`;
    console.error('Recommendations error:', err);
  }
}

/* ---------- Resume Upload Banner Trigger & Extracted Profile Card ---------- */
const resumeHeroUploadBtn = document.getElementById('resumeHeroUploadBtn');
const resumeHeroFileInput = document.getElementById('resumeHeroFileInput');
const resumeHeroStatus = document.getElementById('resumeHeroStatus');

function safeExternalHref(rawUrl) {
  const s = String(rawUrl || '').trim();
  if (!s) return null;
  if (/^https?:\/\//i.test(s)) return s;
  if (/^[a-z0-9.-]+\.[a-z]{2,}/i.test(s)) return `https://${s}`;
  return null;
}

function renderResumeExtractionCards(fileName, rawProfileData) {
  const pd = rawProfileData || {};
  const skills = Array.isArray(pd.skills) ? pd.skills : [];

  const resultCard = document.getElementById('resumeHeroResultCard');
  const resultTitle = document.getElementById('resumeHeroResultTitle');
  const resultMeta = document.getElementById('resumeHeroResultMeta');
  const skillsWrap = document.getElementById('resumeHeroSkillsWrap');
  if (resultCard) resultCard.hidden = false;
  if (resultTitle) resultTitle.textContent = fileName || 'Latest Uploaded Resume';
  if (resultMeta) resultMeta.textContent = `${skills.length} skill(s) extracted`;
  if (skillsWrap) {
    skillsWrap.innerHTML = '';
    if (skills.length) {
      skills.forEach((sk) => {
        const chip = document.createElement('span');
        chip.className = 'chip';
        chip.textContent = sk;
        skillsWrap.appendChild(chip);
      });
    } else {
      const emptyNote = document.createElement('span');
      emptyNote.style.fontSize = '13px';
      emptyNote.style.color = 'var(--text-muted)';
      emptyNote.textContent = 'Not found in resume';
      skillsWrap.appendChild(emptyNote);
    }
  }

  const profileCard = document.getElementById('resumeExtractedProfileCard');
  const profileBody = document.getElementById('resumeExtractedProfileBody');
  if (!profileCard || !profileBody) return;
  profileCard.hidden = false;

  const contact = pd.contact || {};
  const links = pd.links || {};
  const quals = pd.qualifications || {};

  const fullName = pd.full_name || 'Not found in resume';
  const email = pd.email || contact.email || 'Not found in resume';
  const phone = pd.phone || contact.phone || 'Not found in resume';
  const location = pd.location || contact.location || 'Not found in resume';

  const linkDefs = [
    ['LinkedIn', pd.linkedin_url || links.linkedin],
    ['GitHub', pd.github_url || links.github],
    ['Portfolio / Website', pd.portfolio_url || links.portfolio || links.website],
  ];
  const linksHtml = linkDefs.map(([label, val]) => {
    const href = safeExternalHref(val);
    return `
      <div class="info-item">
        <span>${escapeHtml(label)}</span>
        ${href
          ? `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer" style="font-size:13.5px;font-weight:600;color:var(--primary);word-break:break-all">${escapeHtml(val)}</a>`
          : `<strong style="color:var(--text-muted);font-weight:500">Not found in resume</strong>`}
      </div>
    `;
  }).join('');

  const summaryText = (pd.summary || quals.summary || '').trim();
  const certs = Array.isArray(pd.certifications_items)
    ? pd.certifications_items
    : (Array.isArray(quals.certifications) ? quals.certifications : []);
  const edu = Array.isArray(pd.education_items)
    ? pd.education_items
    : (Array.isArray(pd.education) ? pd.education : []);
  const exp = Array.isArray(pd.experience_items)
    ? pd.experience_items
    : (Array.isArray(pd.experience) ? pd.experience : []);
  const proj = Array.isArray(pd.projects_items)
    ? pd.projects_items
    : (Array.isArray(pd.projects) ? pd.projects : []);

  const certsHtml = certs.length
    ? `<div class="chip-group" style="margin-top:10px">${certs.map(c => {
        const meta = [c.issuing_organization, c.issue_date].filter(Boolean).join(' · ');
        const lbl = meta ? `${c.certification_name} (${meta})` : (c.certification_name || 'Certification');
        return `<span class="badge badge-admin">${escapeHtml(lbl)}</span>`;
      }).join('')}</div>`
    : `<p style="margin:8px 0 0;font-size:13px;color:var(--text-muted)">No certifications listed in resume.</p>`;

  function formatEducationEntry(e) {
    let degreeTitle = String(e.degree || '').replace(/\s+/g, ' ').trim();
    const tailParts = [
      e.institution,
      e.field_of_study,
      e.graduation_year ? String(e.graduation_year) : '',
      e.grade,
    ]
      .map(v => String(v || '').replace(/\s+/g, ' ').trim())
      .filter(Boolean);

    // Join wrapped split degree titles like "M.S. in Artificial Intelligence &" + "Linguistics".
    while (/(?:&|\band|\bin|\bof|[,/\-–—])$/i.test(degreeTitle) && tailParts.length) {
      const nextPart = tailParts.shift();
      degreeTitle = `${degreeTitle} ${nextPart}`.replace(/\s+/g, ' ').trim();
    }
    return {
      degreeTitle: degreeTitle || 'Degree',
      subtitle: tailParts.join(' · ') || 'Not found in resume',
    };
  }

  const eduHtml = edu.length
    ? `<div class="entries-list">${edu.map((e, idx) => {
        const formatted = formatEducationEntry(e);
        return `
          <div class="entry-card" style="background:#F8FAFC">
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--primary);margin-bottom:4px">Education (${idx + 1})</div>
            <strong>${escapeHtml(formatted.degreeTitle)}</strong>
            <div class="entry-sub">${escapeHtml(formatted.subtitle)}</div>
          </div>
        `;
      }).join('')}</div>`
    : `<p style="margin:0;font-size:13px;color:var(--text-muted)">Not found in resume</p>`;

  const expHtml = exp.length
    ? `<div class="entries-list">${exp.map((e, idx) => {
        const dates = [e.start_date, e.end_date].filter(Boolean).join(' – ');
        const sub = [e.company, dates].filter(Boolean).join(' · ');
        const lines = String(e.description || '').split('\n').map(s => s.trim()).filter(Boolean);
        const bullets = lines.length
          ? `<ul style="margin:8px 0 0 18px;padding:0;font-size:13px;color:var(--text-secondary);line-height:1.5">${lines.map(l => `<li>${escapeHtml(l)}</li>`).join('')}</ul>`
          : '';
        return `
          <div class="entry-card" style="background:#F8FAFC">
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--primary);margin-bottom:4px">Experience (${idx + 1})</div>
            <strong>${escapeHtml(e.job_title || 'Role')}</strong>
            ${sub ? `<div class="entry-sub">${escapeHtml(sub)}</div>` : ''}
            ${bullets}
          </div>
        `;
      }).join('')}</div>`
    : `<p style="margin:0;font-size:13px;color:var(--text-muted)">Not found in resume</p>`;

  const projHtml = proj.length
    ? `<div class="entries-list">${proj.map((pr, idx) => {
        const techTags = String(pr.technologies || '').split(',').map(s => s.trim()).filter(Boolean);
        const techHtml = techTags.length
          ? `<div class="chip-group" style="margin:6px 0 0;gap:4px">${techTags.map(t => `<span class="chip" style="padding:2px 8px;font-size:11px">${escapeHtml(t)}</span>`).join('')}</div>`
          : '';
        const pHref = safeExternalHref(pr.project_url);
        return `
          <div class="entry-card" style="background:#F8FAFC">
            <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--primary);margin-bottom:4px">Project (${idx + 1})</div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
              <strong>${escapeHtml(pr.project_name || 'Project')}</strong>
              ${pHref ? `<a href="${escapeHtml(pHref)}" target="_blank" rel="noopener noreferrer" style="font-size:12px;color:var(--primary)">Project Link</a>` : ''}
            </div>
            ${techHtml}
            ${pr.description ? `<p class="entry-desc" style="margin-top:6px">${escapeHtml(pr.description)}</p>` : ''}
          </div>
        `;
      }).join('')}</div>`
    : `<p style="margin:0;font-size:13px;color:var(--text-muted)">Not found in resume</p>`;

  profileBody.innerHTML = `
    <div style="display:grid;gap:18px">
      <div>
        <h4 style="margin:0 0 10px;font-size:14px;color:#0F172A">Identity &amp; Contact</h4>
        <div class="info-grid" style="margin-bottom:0">
          <div class="info-item"><span>Full Name</span><strong>${escapeHtml(fullName)}</strong></div>
          <div class="info-item"><span>Email</span><strong>${escapeHtml(email)}</strong></div>
          <div class="info-item"><span>Phone</span><strong>${escapeHtml(phone)}</strong></div>
          <div class="info-item"><span>Location</span><strong>${escapeHtml(location)}</strong></div>
          ${linksHtml}
        </div>
      </div>

      <div>
        <h4 style="margin:0 0 8px;font-size:14px;color:#0F172A">Qualifications &amp; Certifications</h4>
        <div class="entry-card" style="background:#F8FAFC">
          <p style="margin:0;font-size:13.5px;color:var(--text-secondary);line-height:1.55">${escapeHtml(summaryText || 'Not found in resume')}</p>
          ${certsHtml}
        </div>
      </div>

      <div>
        <h4 style="margin:0 0 8px;font-size:14px;color:#0F172A">Education</h4>
        ${eduHtml}
      </div>

      <div>
        <h4 style="margin:0 0 8px;font-size:14px;color:#0F172A">Experience</h4>
        ${expHtml}
      </div>

      <div>
        <h4 style="margin:0 0 8px;font-size:14px;color:#0F172A">Projects</h4>
        ${projHtml}
      </div>
    </div>
  `;
}

resumeHeroUploadBtn?.addEventListener('click', () => {
  if (!resumeHeroFileInput) return;
  resumeHeroFileInput.value = '';
  resumeHeroFileInput.click();
});

resumeHeroFileInput?.addEventListener('change', async () => {
  const file = resumeHeroFileInput.files?.[0];
  if (!file) return;
  const lower = (file.name || '').trim().toLowerCase();
  const mime = (file.type || '').trim().toLowerCase();
  const isPdf = lower.endsWith('.pdf') || (!lower.includes('.') && mime === 'application/pdf');
  const isDocx = lower.endsWith('.docx') || (
    !lower.includes('.') && mime === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
  );
  if (!isPdf && !isDocx) {
    if (resumeHeroStatus) setStatus(resumeHeroStatus, 'Please select a PDF or DOCX file.', true);
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    if (resumeHeroStatus) setStatus(resumeHeroStatus, 'File exceeds the 10 MB maximum size limit.', true);
    return;
  }

  if (resumeHeroUploadBtn) {
    resumeHeroUploadBtn.disabled = true;
    resumeHeroUploadBtn.textContent = 'Uploading…';
  }
  if (resumeHeroStatus) setStatus(resumeHeroStatus, `Uploading and parsing ${file.name}…`);

  try {
    const fd = new FormData();
    fd.append('file', file);
    const data = await apiFetch('/api/resumes/parse', { method: 'POST', body: fd });
    const pd = data.profile_data || {};
    const skills = Array.isArray(pd.skills) ? pd.skills : [];

    renderResumeExtractionCards(data.file_name || file.name, pd);

    if (resumeHeroStatus) {
      setStatus(resumeHeroStatus, `Parsed "${data.file_name || file.name}" successfully (${skills.length} skill(s) extracted).`);
    }
    loadDashboard().catch(() => {});
  } catch (err) {
    if (err.status === 401) {
      clearToken();
      window.location.replace('login.html');
      return;
    }
    if (resumeHeroStatus) setStatus(resumeHeroStatus, err.message || 'Resume parsing failed.', true);
  } finally {
    if (resumeHeroUploadBtn) {
      resumeHeroUploadBtn.disabled = false;
      resumeHeroUploadBtn.textContent = 'Resume Upload & Profile Extraction';
    }
  }
});

/* ---------- Settings Password Change ---------- */
document.getElementById('changePasswordForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = document.getElementById('changePasswordBtn');
  const status = document.getElementById('passwordStatus');
  const currentPassword = document.getElementById('currPassword').value;
  const newPassword = document.getElementById('newPassword').value;
  const confirmPassword = document.getElementById('confirmPassword').value;

  if (newPassword !== confirmPassword) {
    setStatus(status, 'New passwords do not match.', true);
    return;
  }
  btn.disabled = true;
  setStatus(status, 'Updating password…');
  try {
    const res = await apiFetch('/api/auth/change-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    document.getElementById('changePasswordForm').reset();
    setStatus(status, res.message || 'Password updated successfully.');
  } catch (err) {
    setStatus(status, err.message || 'Failed to update password.', true);
  } finally {
    btn.disabled = false;
  }
});

/* ---------- Settings Self-Delete Account Modal ---------- */
const deleteAccountBtn = document.getElementById('settingsDeleteAccountBtn');
const deleteAccountModal = document.getElementById('deleteAccountModal');
const deleteAccountCloseBtn = document.getElementById('deleteAccountCloseBtn');
const cancelDeleteAccountBtn = document.getElementById('cancelDeleteAccountBtn');
const confirmDeleteAccountBtn = document.getElementById('confirmDeleteAccountBtn');
const deleteAccountErrorMsg = document.getElementById('deleteAccountErrorMsg');

function closeDeleteAccountModal() {
  if (deleteAccountModal) deleteAccountModal.hidden = true;
  if (deleteAccountErrorMsg) {
    deleteAccountErrorMsg.textContent = '';
    deleteAccountErrorMsg.hidden = true;
  }
  if (confirmDeleteAccountBtn) {
    confirmDeleteAccountBtn.disabled = false;
    confirmDeleteAccountBtn.textContent = 'Delete Permanently';
  }
  if (cancelDeleteAccountBtn) cancelDeleteAccountBtn.disabled = false;
}

deleteAccountBtn?.addEventListener('click', () => {
  if (!deleteAccountModal) return;
  closeDeleteAccountModal();
  deleteAccountModal.hidden = false;
});

deleteAccountCloseBtn?.addEventListener('click', closeDeleteAccountModal);
cancelDeleteAccountBtn?.addEventListener('click', closeDeleteAccountModal);
deleteAccountModal?.addEventListener('click', (e) => {
  if (e.target === deleteAccountModal) closeDeleteAccountModal();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && deleteAccountModal && !deleteAccountModal.hidden) {
    closeDeleteAccountModal();
  }
});

confirmDeleteAccountBtn?.addEventListener('click', async () => {
  if (confirmDeleteAccountBtn) {
    confirmDeleteAccountBtn.disabled = true;
    confirmDeleteAccountBtn.textContent = 'Deleting…';
  }
  if (cancelDeleteAccountBtn) cancelDeleteAccountBtn.disabled = true;
  if (deleteAccountErrorMsg) {
    deleteAccountErrorMsg.textContent = '';
    deleteAccountErrorMsg.hidden = true;
  }

  try {
    await apiFetch('/api/auth/me', { method: 'DELETE' });
    try {
      localStorage.removeItem(getDismissedRolesStorageKey());
    } catch {
      // Ignore storage cleanup errors
    }
    clearToken();
    window.location.replace('login.html');
  } catch (err) {
    if (deleteAccountErrorMsg) {
      deleteAccountErrorMsg.textContent = err.message || 'Failed to delete account.';
      deleteAccountErrorMsg.hidden = false;
    }
    if (confirmDeleteAccountBtn) {
      confirmDeleteAccountBtn.disabled = false;
      confirmDeleteAccountBtn.textContent = 'Delete Permanently';
    }
    if (cancelDeleteAccountBtn) cancelDeleteAccountBtn.disabled = false;
  }
});

/* ---------- Boot ---------- */
(async function initCandidatePortal() {
  const session = await fetchCurrentSession().catch(() => null);
  if (!session || !session.user) {
    window.location.replace('login.html');
    return;
  }
  if (session.user.role === 'admin') {
    window.location.replace('admin.html');
    return;
  }

  applySidebarCollapseState();
  updateHeaderAndSettings(session.user);
  appRoot.hidden = false;

  const initialHash = window.location.hash.replace('#', '');
  navigateTo(resolveCandidatePage(initialHash));

  await loadDashboard().catch(() => {});
})();
