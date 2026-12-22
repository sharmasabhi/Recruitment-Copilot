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
let selectedResumeFile = null;
let reviewState = {
  skills: [],
  education: [],
  experience: [],
  projects: [],
  certifications: [],
};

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
  document.getElementById('welcomeHeading').textContent = merged.full_name
    ? `Welcome back, ${merged.full_name}`
    : 'Welcome back';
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
  } else {
    resumeBadge.textContent = 'Not Uploaded';
    resumeBadge.className = 'badge badge-muted';
    resumeStatusEl.textContent = 'No resume uploaded';
    resumeMeta.textContent = 'Upload a PDF or DOCX resume to extract your details.';
  }

  const c = data.counts || {};
  const totalItems = (c.skills || 0) + (c.education || 0) + (c.experience || 0) + (c.projects || 0) + (c.certifications || 0);
  document.getElementById('dashSavedCount').textContent = String(totalItems);
  document.getElementById('dashSavedBreakdown').textContent =
    `${c.skills || 0} skills · ${c.education || 0} education · ${c.experience || 0} experience · ${c.projects || 0} projects`;

  const actWrap = document.getElementById('dashActivityContainer');
  actWrap.innerHTML = '';
  const activity = data.recent_activity || [];
  if (!activity.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.innerHTML = `
      <h3>No recent activity yet</h3>
      <p>Upload your resume or complete your profile details to get started.</p>
    `;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = 'Upload Resume';
    btn.addEventListener('click', () => navigateTo('resume'));
    empty.appendChild(btn);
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

async function loadPersonalRecommendations() {
  const wrap = document.getElementById('candidateRecommendationsWrap');
  const extractedWrap = document.getElementById('dashExtractedSections');
  const roleBadge = document.getElementById('heroTargetRoleBadge');
  if (!wrap) return;

  try {
    const data = await apiFetch('/api/candidate/recommendations');
    if (roleBadge) {
      roleBadge.textContent = `Target Role: ${data.target_role || 'Software & AI Engineer'}`;
    }

    const jobs = data.recommended_jobs || [];
    const topJob = jobs[0] || null;

    if (!jobs.length) {
      wrap.innerHTML = `<p style="color:var(--text-muted);margin:0">Upload a resume or add skills to unlock personalized job match insights.</p>`;
    } else {
      const cardsHtml = `
        <div class="grid-3" style="margin-bottom:16px">
          ${jobs.map(job => {
            const pctVal = Number(job.match_score || 0);
            const barCls = pctVal >= 85 ? 'lb-score-high' : (pctVal >= 60 ? 'lb-score-mid' : 'lb-score-low');
            const matched = (job.matched_skills || []).slice(0, 4).map(s => `<span class="skill-tag-match">&#x2713; ${escapeHtml(s)}</span>`).join('');
            const missing = (job.missing_skills || []).slice(0, 3).map(s => `<span class="skill-tag-miss">&#x2717; ${escapeHtml(s)}</span>`).join('');
            return `
              <div class="entry-card" style="background:#fff;display:flex;flex-direction:column;justify-content:space-between;gap:10px">
                <div>
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                    <strong style="font-size:14.5px">${escapeHtml(job.job_role)}</strong>
                    <span class="mono ${barCls}" style="font-size:15px;font-weight:700">${pctVal.toFixed(1)}%</span>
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

      wrap.innerHTML = cardsHtml + roadmapHtml;
      wrap.querySelectorAll('input[data-roadmap-skill]').forEach(cb => {
        cb.addEventListener('change', (e) => {
          toggleRoadmapSkill(e.target.dataset.roadmapSkill, e.target.checked);
        });
      });
    }

    // Render extracted profile highlights (hiding empty sections cleanly).
    if (extractedWrap) {
      const ep = data.extracted_profile || {};
      const cards = [];
      if ((ep.skills || []).length) {
        cards.push(`
          <div class="card">
            <div class="card-head"><h3>Extracted &amp; Saved Skills (${ep.skills.length})</h3></div>
            <div class="chip-group">${ep.skills.map(s => `<span class="chip">${escapeHtml(s)}</span>`).join('')}</div>
          </div>
        `);
      }
      if ((ep.experience || []).length) {
        cards.push(`
          <div class="card">
            <div class="card-head"><h3>Experience (${ep.experience.length})</h3></div>
            <div class="entries-list">${ep.experience.map(e => `
              <div class="entry-card">
                <strong>${escapeHtml(e.job_title || 'Role')}</strong>
                <div class="entry-sub">${escapeHtml(e.company || '')}${e.start_date || e.end_date ? ` · ${escapeHtml([e.start_date, e.end_date].filter(Boolean).join(' – '))}` : ''}</div>
              </div>
            `).join('')}</div>
          </div>
        `);
      }
      if ((ep.education || []).length) {
        cards.push(`
          <div class="card">
            <div class="card-head"><h3>Education (${ep.education.length})</h3></div>
            <div class="entries-list">${ep.education.map(e => `
              <div class="entry-card">
                <strong>${escapeHtml(e.degree || 'Degree')}</strong>
                <div class="entry-sub">${escapeHtml([e.institution, e.graduation_year ? String(e.graduation_year) : ''].filter(Boolean).join(' · '))}</div>
              </div>
            `).join('')}</div>
          </div>
        `);
      }
      if ((ep.projects || []).length) {
        cards.push(`
          <div class="card">
            <div class="card-head"><h3>Projects (${ep.projects.length})</h3></div>
            <div class="entries-list">${ep.projects.map(pr => `
              <div class="entry-card">
                <strong>${escapeHtml(pr.project_name || 'Project')}</strong>
                ${pr.technologies ? `<div class="entry-sub">${escapeHtml(pr.technologies)}</div>` : ''}
              </div>
            `).join('')}</div>
          </div>
        `);
      }
      extractedWrap.innerHTML = cards.length ? `<div class="grid-2" style="margin-bottom:18px">${cards.join('')}</div>` : '';
    }
  } catch (err) {
    wrap.innerHTML = `<p style="color:var(--text-muted);margin:0">Personal insights unavailable right now.</p>`;
    console.error('Recommendations error:', err);
  }
}

/* ---------- Two-Column Resume Upload, Processing & Structured Review ---------- */
const fileInput = document.getElementById('resumeFile');
const dropZone = document.getElementById('resumeDropZone');
const selectedFileChip = document.getElementById('selectedFileChip');
const parseBtn = document.getElementById('parseBtn');
const resumeStatus = document.getElementById('resumeStatus');

function setProcessingState(stage) {
  const badge = document.getElementById('processBadge');
  const progressWrap = document.getElementById('parseProgressWrap');
  const progressBar = document.getElementById('parseProgressBar');
  const stepUp = document.getElementById('stepUploaded');
  const stepProc = document.getElementById('stepProcessing');
  const stepRes = document.getElementById('stepResult');

  [stepUp, stepProc, stepRes].forEach((el) => { el.className = 'step-pill'; });
  stepRes.textContent = 'Parsed Successfully';

  if (stage === 'ready') {
    badge.textContent = 'Ready';
    badge.className = 'badge badge-muted';
    progressWrap.hidden = true;
    progressBar.style.width = '0%';
  } else if (stage === 'uploaded') {
    badge.textContent = 'Uploaded';
    badge.className = 'badge badge-admin';
    stepUp.className = 'step-pill done';
    progressWrap.hidden = false;
    progressBar.style.width = '33%';
  } else if (stage === 'processing') {
    badge.textContent = 'Processing';
    badge.className = 'badge badge-warn';
    stepUp.className = 'step-pill done';
    stepProc.className = 'step-pill active';
    progressWrap.hidden = false;
    progressBar.style.width = '68%';
  } else if (stage === 'parsed') {
    badge.textContent = 'Parsed Successfully';
    badge.className = 'badge badge-ok';
    stepUp.className = 'step-pill done';
    stepProc.className = 'step-pill done';
    stepRes.className = 'step-pill done';
    progressWrap.hidden = false;
    progressBar.style.width = '100%';
  } else if (stage === 'failed') {
    badge.textContent = 'Failed';
    badge.className = 'badge badge-err';
    stepUp.className = 'step-pill done';
    stepProc.className = 'step-pill done';
    stepRes.textContent = 'Failed';
    stepRes.className = 'step-pill failed';
    progressWrap.hidden = false;
    progressBar.style.width = '100%';
  }
}

function setSelectedFile(file) {
  setStatus(resumeStatus, '');
  if (!file) {
    selectedResumeFile = null;
    selectedFileChip.hidden = true;
    setProcessingState('ready');
    return;
  }
  const lower = (file.name || '').trim().toLowerCase();
  const mime = (file.type || '').trim().toLowerCase();
  const isPdf = lower.endsWith('.pdf') || (!lower.includes('.') && mime === 'application/pdf');
  const isDocx = lower.endsWith('.docx') || (
    !lower.includes('.') && mime === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
  );
  if (!isPdf && !isDocx) {
    selectedResumeFile = null;
    selectedFileChip.hidden = true;
    setProcessingState('failed');
    setStatus(resumeStatus, 'Please select a PDF or DOCX file.', true);
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    selectedResumeFile = null;
    selectedFileChip.hidden = true;
    setProcessingState('failed');
    setStatus(resumeStatus, 'File exceeds the 10 MB maximum size limit.', true);
    return;
  }
  selectedResumeFile = file;
  document.getElementById('selectedFileType').textContent = isPdf ? 'PDF' : 'DOCX';
  document.getElementById('selectedFileName').textContent = file.name;
  document.getElementById('selectedFileSize').textContent = formatBytes(file.size);
  selectedFileChip.hidden = false;
  setProcessingState('uploaded');
}

fileInput.addEventListener('change', () => setSelectedFile(fileInput.files[0] || null));
document.getElementById('replaceFileBtn').addEventListener('click', () => {
  fileInput.value = '';
  fileInput.click();
});

dropZone.addEventListener('dragover', (e) => {
  e.preventDefault();
  dropZone.classList.add('dragover');
});
dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragover'));
dropZone.addEventListener('drop', (e) => {
  e.preventDefault();
  dropZone.classList.remove('dragover');
  if (e.dataTransfer.files && e.dataTransfer.files[0]) {
    setSelectedFile(e.dataTransfer.files[0]);
  }
});

function renderExtractionSummary(pd, summaryOverride) {
  const summary = summaryOverride || (() => {
    const checks = [
      ['Full Name', Boolean((pd.full_name || '').trim())],
      ['Email', Boolean((pd.email || '').trim())],
      ['Phone', Boolean((pd.phone || '').trim())],
      ['Location', Boolean((pd.location || '').trim())],
      ['Professional Summary', Boolean((pd.summary || '').trim())],
      ['Skills', Boolean(pd.skills && pd.skills.length)],
      ['Education', Boolean((pd.education_items && pd.education_items.length) || pd.education_text)],
      ['Work Experience', Boolean((pd.experience_items && pd.experience_items.length) || pd.experience_text)],
      ['Projects', Boolean((pd.projects_items && pd.projects_items.length) || pd.projects_text)],
      ['Certifications', Boolean((pd.certifications_items && pd.certifications_items.length) || pd.certifications_text)],
      ['LinkedIn', Boolean((pd.linkedin_url || '').trim())],
      ['GitHub', Boolean((pd.github_url || '').trim())],
      ['Portfolio', Boolean((pd.portfolio_url || '').trim())],
    ];
    return {
      extraction_status: 'Completed',
      fields_extracted: checks.filter(([, ok]) => ok).map(([label]) => label),
      fields_missing: checks.filter(([, ok]) => !ok).map(([label]) => label),
    };
  })();

  document.getElementById('extractionStatusLine').textContent = `Extraction Status: ${summary.extraction_status || 'Completed'}`;
  const extWrap = document.getElementById('fieldsExtractedWrap');
  const missWrap = document.getElementById('fieldsMissingWrap');
  extWrap.innerHTML = '';
  missWrap.innerHTML = '';

  const extracted = summary.fields_extracted || [];
  const missing = summary.fields_missing || [];

  if (!extracted.length) {
    const s = document.createElement('span');
    s.className = 'summary-chip summary-chip-miss';
    s.textContent = 'None detected';
    extWrap.appendChild(s);
  } else {
    extracted.forEach((f) => {
      const s = document.createElement('span');
      s.className = 'summary-chip summary-chip-ok';
      s.textContent = f;
      extWrap.appendChild(s);
    });
  }

  if (!missing.length) {
    const s = document.createElement('span');
    s.className = 'summary-chip summary-chip-ok';
    s.textContent = 'All supported fields extracted';
    missWrap.appendChild(s);
  } else {
    missing.forEach((f) => {
      const s = document.createElement('span');
      s.className = 'summary-chip summary-chip-miss';
      s.textContent = f;
      missWrap.appendChild(s);
    });
  }
}

function renderReviewSkills() {
  const wrap = document.getElementById('revSkillsWrap');
  wrap.innerHTML = '';
  if (!reviewState.skills.length) {
    const p = document.createElement('p');
    p.textContent = 'No skills extracted.';
    p.style.margin = '0';
    wrap.appendChild(p);
    return;
  }
  reviewState.skills.forEach((skill, idx) => {
    const chip = document.createElement('span');
    chip.className = 'skill-chip';
    const label = document.createElement('span');
    label.textContent = skill;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '×';
    btn.addEventListener('click', () => {
      reviewState.skills.splice(idx, 1);
      renderReviewSkills();
    });
    chip.append(label, btn);
    wrap.appendChild(chip);
  });
}

document.getElementById('revAddSkillBtn').addEventListener('click', () => {
  const input = document.getElementById('revSkillInput');
  const val = input.value.trim();
  if (val && !reviewState.skills.includes(val)) {
    reviewState.skills.push(val);
    input.value = '';
    renderReviewSkills();
  }
});

function createField(labelText, value, onChange, type = 'text', span2 = false) {
  const wrap = document.createElement('div');
  wrap.className = span2 ? 'field span-2' : 'field';
  const lbl = document.createElement('label');
  lbl.textContent = labelText;
  const el = type === 'textarea' ? document.createElement('textarea') : document.createElement('input');
  if (type !== 'textarea') el.type = type;
  el.value = value ?? '';
  el.addEventListener('input', () => onChange(el.value));
  wrap.append(lbl, el);
  return wrap;
}

function renderEditableReviewCards(containerId, list, emptyMsg, fieldsBuilder) {
  const container = document.getElementById(containerId);
  container.innerHTML = '';
  if (!list.length) {
    const p = document.createElement('p');
    p.textContent = emptyMsg;
    p.style.margin = '0';
    container.appendChild(p);
    return;
  }
  list.forEach((item, idx) => {
    const card = document.createElement('div');
    card.className = 'entry-card';
    const top = document.createElement('div');
    top.className = 'card-head';
    top.style.marginBottom = '10px';
    const title = document.createElement('strong');
    title.textContent = `Entry ${idx + 1}`;
    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'btn-danger-outline btn-sm';
    removeBtn.textContent = 'Remove';
    removeBtn.addEventListener('click', () => {
      list.splice(idx, 1);
      renderAllReviewLists();
    });
    top.append(title, removeBtn);

    const grid = document.createElement('div');
    grid.className = 'form-grid';
    fieldsBuilder(item).forEach((f) => grid.appendChild(f));
    card.append(top, grid);
    container.appendChild(card);
  });
}

function renderAllReviewLists() {
  renderReviewSkills();
  renderEditableReviewCards('revEduList', reviewState.education, 'No education entries extracted.', (item) => [
    createField('Degree', item.degree, (v) => { item.degree = v; }),
    createField('Institution', item.institution, (v) => { item.institution = v; }),
    createField('Field of Study', item.field_of_study, (v) => { item.field_of_study = v; }),
    createField('Graduation Year', item.graduation_year, (v) => { item.graduation_year = v ? Number(v) : null; }, 'number'),
    createField('Grade', item.grade, (v) => { item.grade = v; }),
  ]);
  renderEditableReviewCards('revExpList', reviewState.experience, 'No work experience extracted.', (item) => [
    createField('Job Title', item.job_title, (v) => { item.job_title = v; }),
    createField('Company', item.company, (v) => { item.company = v; }),
    createField('Start Date', item.start_date, (v) => { item.start_date = v; }),
    createField('End Date', item.end_date, (v) => { item.end_date = v; }),
    createField('Description', item.description, (v) => { item.description = v; }, 'textarea', true),
  ]);
  renderEditableReviewCards('revProjList', reviewState.projects, 'No projects extracted.', (item) => [
    createField('Project Name', item.project_name, (v) => { item.project_name = v; }),
    createField('Technologies', item.technologies, (v) => { item.technologies = v; }),
    createField('Project Link', item.project_url, (v) => { item.project_url = v; }, 'url', true),
    createField('Description', item.description, (v) => { item.description = v; }, 'textarea', true),
  ]);
  renderEditableReviewCards('revCertList', reviewState.certifications, 'No certifications extracted.', (item) => [
    createField('Certification Name', item.certification_name, (v) => { item.certification_name = v; }),
    createField('Issuing Organization', item.issuing_organization, (v) => { item.issuing_organization = v; }),
    createField('Date', item.issue_date, (v) => { item.issue_date = v; }),
    createField('Credential URL', item.credential_url, (v) => { item.credential_url = v; }, 'url'),
  ]);
}

document.getElementById('revAddEduBtn').addEventListener('click', () => {
  reviewState.education.push({ degree: '', institution: '', field_of_study: '', graduation_year: null, grade: '' });
  renderAllReviewLists();
});
document.getElementById('revAddExpBtn').addEventListener('click', () => {
  reviewState.experience.push({ job_title: '', company: '', start_date: '', end_date: '', description: '' });
  renderAllReviewLists();
});
document.getElementById('revAddProjBtn').addEventListener('click', () => {
  reviewState.projects.push({ project_name: '', technologies: '', project_url: '', description: '' });
  renderAllReviewLists();
});
document.getElementById('revAddCertBtn').addEventListener('click', () => {
  reviewState.certifications.push({ certification_name: '', issuing_organization: '', issue_date: '', credential_url: '' });
  renderAllReviewLists();
});

function populateReviewSections(pd, extractionSummary) {
  document.getElementById('revFullName').value = pd.full_name || currentUser?.full_name || '';
  document.getElementById('revEmail').value = pd.email || currentUser?.email || '';
  document.getElementById('revPhone').value = pd.phone || '';
  document.getElementById('revLocation').value = pd.location || '';
  document.getElementById('revLinkedin').value = pd.linkedin_url || '';
  document.getElementById('revGithub').value = pd.github_url || '';
  document.getElementById('revPortfolio').value = pd.portfolio_url || '';
  document.getElementById('revSummary').value = pd.summary || '';

  reviewState = {
    skills: Array.isArray(pd.skills) ? [...pd.skills] : [],
    education: Array.isArray(pd.education_items) ? pd.education_items.map((x) => ({ ...x })) : [],
    experience: Array.isArray(pd.experience_items) ? pd.experience_items.map((x) => ({ ...x })) : [],
    projects: Array.isArray(pd.projects_items) ? pd.projects_items.map((x) => ({ ...x })) : [],
    certifications: Array.isArray(pd.certifications_items) ? pd.certifications_items.map((x) => ({ ...x })) : [],
  };

  renderExtractionSummary(pd, extractionSummary);
  renderAllReviewLists();
  document.getElementById('resumeEmptyState').hidden = true;
  document.getElementById('parsedReviewContainer').hidden = false;
}

parseBtn.addEventListener('click', async () => {
  if (!selectedResumeFile) {
    setStatus(resumeStatus, 'Please choose a PDF or DOCX resume first.', true);
    return;
  }
  parseBtn.disabled = true;
  setProcessingState('processing');
  setStatus(resumeStatus, 'Processing resume…');
  setStatus(document.getElementById('applyParsedStatus'), '');

  const fd = new FormData();
  fd.append('file', selectedResumeFile);
  try {
    const data = await apiFetch('/api/resumes/parse', { method: 'POST', body: fd });
    setProcessingState('parsed');
    setStatus(resumeStatus, 'Parsed successfully. Review and edit your details on the right.');
    populateReviewSections(data.profile_data || {}, data.extraction_summary || null);
    loadDashboard().catch(() => {});
  } catch (err) {
    if (err.status === 401) {
      clearToken();
      window.location.replace('login.html');
      return;
    }
    setProcessingState('failed');
    setStatus(resumeStatus, err.message || 'Resume parsing failed.', true);
  } finally {
    parseBtn.disabled = false;
  }
});

async function saveReviewedProfile() {
  const topBtn = document.getElementById('applyParsedBtn');
  const botBtn = document.getElementById('applyParsedBottomBtn');
  const status = document.getElementById('applyParsedStatus');
  topBtn.disabled = true;
  botBtn.disabled = true;
  setStatus(status, 'Saving structured profile to database…');
  try {
    const updated = await apiFetch('/api/candidate/profile/apply-parsed', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        profile: {
          full_name: document.getElementById('revFullName').value.trim(),
          phone: document.getElementById('revPhone').value.trim() || null,
          location: document.getElementById('revLocation').value.trim() || null,
          linkedin_url: document.getElementById('revLinkedin').value.trim() || null,
          github_url: document.getElementById('revGithub').value.trim() || null,
          portfolio_url: document.getElementById('revPortfolio').value.trim() || null,
          summary: document.getElementById('revSummary').value.trim() || null,
        },
        skills: reviewState.skills,
        education: reviewState.education.map((e) => ({
          degree: e.degree || '',
          institution: e.institution || '',
          field_of_study: e.field_of_study || null,
          graduation_year: e.graduation_year ? Number(e.graduation_year) : null,
          grade: e.grade || null,
        })),
        experience: reviewState.experience.map((e) => ({
          job_title: e.job_title || '',
          company: e.company || '',
          start_date: e.start_date || null,
          end_date: e.end_date || null,
          description: e.description || null,
        })),
        projects: reviewState.projects.map((p) => ({
          project_name: p.project_name || '',
          technologies: p.technologies || null,
          project_url: p.project_url || null,
          description: p.description || null,
        })),
        certifications: reviewState.certifications.map((c) => ({
          certification_name: c.certification_name || '',
          issuing_organization: c.issuing_organization || null,
          issue_date: c.issue_date || null,
          credential_url: c.credential_url || null,
        })),
      }),
    });
    if (updated?.profile) {
      updateHeaderAndSettings(updated.profile);
    }
    setStatus(status, 'Profile saved successfully.');
    loadDashboard().catch(() => {});
  } catch (err) {
    setStatus(status, err.message || 'Could not save profile.', true);
  } finally {
    topBtn.disabled = false;
    botBtn.disabled = false;
  }
}

document.getElementById('applyParsedBtn').addEventListener('click', saveReviewedProfile);
document.getElementById('applyParsedBottomBtn').addEventListener('click', saveReviewedProfile);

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
  setProcessingState('ready');
  appRoot.hidden = false;

  const initialHash = window.location.hash.replace('#', '');
  navigateTo(resolveCandidatePage(initialHash));

  await loadDashboard().catch(() => {});
})();
