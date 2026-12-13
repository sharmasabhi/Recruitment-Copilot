/* global apiFetch, escapeHtml, formatDateTime, setText, skillGapModal, skillGapModalTitle, skillGapModalBody, downloadJsonFile, loaded, loadOverview */

'use strict';

(function initMilestone3Admin() {
  let activeAdminSession = null;
  let cachedInterviewReports = [];
  window.currentGeneratedInterview = null;

  function selectedRole() {
    const sel = document.getElementById('intRoleSelect')?.value || 'Data Scientist';
    if (sel === '__custom__') {
      return (document.getElementById('intCustomRoleInput')?.value || '').trim() || 'Software Engineer';
    }
    return sel;
  }

  function setMsg(id, text, isError = false) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = text || '';
    el.className = text ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
  }

  document.getElementById('intRoleSelect')?.addEventListener('change', (e) => {
    const wrap = document.getElementById('intCustomRoleWrap');
    if (wrap) wrap.hidden = e.target.value !== '__custom__';
  });

  function renderGeneratedQuestions(data) {
    const wrap = document.getElementById('generatedQuestionsWrap');
    if (!wrap) return;
    const qs = data.questions || [];
    if (!qs.length) {
      wrap.hidden = true;
      wrap.innerHTML = '';
      return;
    }

    wrap.hidden = false;
    wrap.innerHTML = `
      <div class="micro-heading" style="margin-top:0">GENERATED QUESTIONS (${qs.length}) · ${escapeHtml(data.role)} (${escapeHtml(data.difficulty)})</div>
      <div class="entries-list">
        ${qs.map(q => `
          <div class="entry-card" style="background:#FFFFFF">
            <div class="entry-head">
              <div>
                <strong>Q${q.id}. ${escapeHtml(q.question)}</strong>
                <div class="entry-sub">${escapeHtml(q.category || 'Technical')}</div>
              </div>
              <span class="badge badge-admin">${escapeHtml(q.difficulty || data.difficulty)}</span>
            </div>
            <div class="chip-group" style="margin-top:8px">
              ${(q.expected_concepts || []).map(c => `<span class="parsed-skill-tag" style="padding:3px 9px;font-size:11.5px">${escapeHtml(c)}</span>`).join('')}
            </div>
          </div>
        `).join('')}
      </div>
    `;
  }

  function clampQuestionCount(val, fallback = 5) {
    const parsed = parseInt(String(val ?? ''), 10);
    if (Number.isNaN(parsed)) return fallback;
    return Math.min(10, Math.max(1, parsed));
  }

  function bindQuestionCountGuard(inputId) {
    const el = document.getElementById(inputId);
    if (!el) return;
    el.min = '1';
    el.max = '10';
    el.step = '1';

    const enforceBounds = (allowEmpty) => {
      const raw = String(el.value ?? '').trim();
      if (!raw) {
        if (!allowEmpty) el.value = '5';
        return;
      }
      const clamped = clampQuestionCount(raw, 5);
      if (String(clamped) !== raw) {
        el.value = String(clamped);
      }
    };

    el.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowUp' && Number(el.value || 0) >= 10) {
        event.preventDefault();
        el.value = '10';
      } else if (event.key === 'ArrowDown' && el.value !== '' && Number(el.value) <= 1) {
        event.preventDefault();
        el.value = '1';
      }
    });
    el.addEventListener('input', () => enforceBounds(true));
    el.addEventListener('change', () => enforceBounds(false));
    el.addEventListener('paste', () => setTimeout(() => enforceBounds(false), 0));
  }

  function clearAdminSimulator() {
    activeAdminSession = null;
    const panel = document.getElementById('adminSimulatorPanel');
    const body = document.getElementById('adminSimQuestionsBody');
    if (panel) panel.hidden = true;
    if (body) body.innerHTML = '';
    setText('adminSimMeta', '');
    setMsg('adminSimStatusMsg', '');
  }

  function matchesGeneratedInterview(saved, role, difficulty, count) {
    if (!saved || !Array.isArray(saved.questions)) return false;
    const norm = (val) => String(val || '').trim().toLowerCase();
    return (
      saved.questions.length === count &&
      Number(saved.count) === count &&
      (norm(saved.role) === norm(role) || norm(saved.requestedRole) === norm(role)) &&
      norm(saved.difficulty) === norm(difficulty)
    );
  }

  bindQuestionCountGuard('intCountInput');

  document.getElementById('generateQuestionsBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('generateQuestionsBtn');
    const role = selectedRole();
    const difficulty = document.getElementById('intDifficultySelect')?.value || 'Medium';
    const countInput = document.getElementById('intCountInput');
    const count = clampQuestionCount(countInput?.value, 5);
    if (countInput) countInput.value = String(count);
    btn.disabled = true;
    setMsg('intGenStatusMsg', `Generating ${difficulty} questions for ${role}…`);
    try {
      const data = await apiFetch('/api/interview/generate-questions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role, difficulty, count }),
      });
      const qs = Array.isArray(data.questions) ? data.questions : [];
      window.currentGeneratedInterview = {
        requestedRole: role,
        role: data.role,
        difficulty: data.difficulty,
        count: Number(data.count || qs.length),
        engine: data.engine || 'Ready',
        questions: qs,
      };
      clearAdminSimulator();
      renderGeneratedQuestions(data);
      setMsg('intGenStatusMsg', `Generated ${data.count} ${data.difficulty} questions for ${data.role}.`);
    } catch (err) {
      setMsg('intGenStatusMsg', err.message || 'Failed to generate questions.', true);
    } finally {
      btn.disabled = false;
    }
  });

  function renderAdminSimulator(session) {
    activeAdminSession = session;
    const panel = document.getElementById('adminSimulatorPanel');
    const body = document.getElementById('adminSimQuestionsBody');
    if (!panel || !body) return;
    panel.hidden = false;
    const qTotal = (session.questions || []).length;
    setText(
      'adminSimMeta',
      `${session.job_role} (${session.difficulty}) · ${qTotal} Question${qTotal === 1 ? '' : 's'} · Session ${session.session_id.slice(0, 8)}`
    );
    setMsg('adminSimStatusMsg', '');

    body.innerHTML = (session.questions || []).map(q => `
      <div class="entry-card" style="background:#FFFFFF" id="adminSimQCard-${q.id}">
        <div class="entry-head">
          <strong>Q${q.id}. ${escapeHtml(q.question)}</strong>
          <span class="badge badge-muted" id="adminSimScoreBadge-${q.id}">Pending</span>
        </div>
        <div class="chip-group" style="margin:6px 0 10px">
          ${(q.expected_concepts || []).map(c => `<span class="parsed-skill-tag" style="padding:2px 8px;font-size:11px">${escapeHtml(c)}</span>`).join('')}
        </div>
        <div class="field" style="margin-bottom:8px">
          <textarea id="adminSimAns-${q.id}" rows="3" style="min-height:76px" placeholder="Enter candidate answer to evaluate…"></textarea>
        </div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <button type="button" class="btn-secondary btn-sm" data-admin-eval-q="${q.id}">Evaluate Answer</button>
          <span id="adminSimFb-${q.id}" style="font-size:12.5px;color:#475569"></span>
        </div>
        <div class="chip-group" id="adminSimChips-${q.id}" style="margin-top:8px"></div>
      </div>
    `).join('');

    body.querySelectorAll('button[data-admin-eval-q]').forEach(btn => {
      btn.addEventListener('click', async () => {
        if (!activeAdminSession) return;
        const qid = Number(btn.dataset.adminEvalQ);
        const ans = (document.getElementById(`adminSimAns-${qid}`)?.value || '').trim();
        if (!ans) {
          setMsg('adminSimStatusMsg', `Please enter an answer for Q${qid} before evaluating.`, true);
          return;
        }
        btn.disabled = true;
        btn.textContent = 'Evaluating…';
        try {
          const res = await apiFetch('/api/interview/submit-answer', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: activeAdminSession.session_id, question_id: qid, answer: ans }),
          });
          const ev = res.evaluation || {};
          const badge = document.getElementById(`adminSimScoreBadge-${qid}`);
          if (badge) {
            badge.textContent = `${Number(ev.score || 0).toFixed(1)}%`;
            badge.className = `badge mono ${ev.score >= 80 ? 'badge-ok' : (ev.score >= 60 ? 'badge-admin' : 'badge-warn')}`;
          }
          setText(`adminSimFb-${qid}`, ev.feedback || '');
          const chipsWrap = document.getElementById(`adminSimChips-${qid}`);
          if (chipsWrap) {
            const mHtml = (ev.matched_concepts || []).map(c => `<span class="skill-tag-match">&#x2713; ${escapeHtml(c)}</span>`).join('');
            const xHtml = (ev.missing_concepts || []).map(c => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(c)}</span>`).join('');
            chipsWrap.innerHTML = mHtml + xHtml;
          }
        } catch (err) {
          setMsg('adminSimStatusMsg', err.message || 'Evaluation failed.', true);
        } finally {
          btn.disabled = false;
          btn.textContent = 'Evaluate Answer';
        }
      });
    });
  }

  document.getElementById('startAdminSimBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('startAdminSimBtn');
    const role = selectedRole();
    const difficulty = document.getElementById('intDifficultySelect')?.value || 'Medium';
    const countInput = document.getElementById('intCountInput');
    const count = clampQuestionCount(countInput?.value, 5);
    if (countInput) countInput.value = String(count);
    const candidate_name = (document.getElementById('adminSimCandName')?.value || 'HR Preview Candidate').trim();
    const candidate_email = (document.getElementById('adminSimCandEmail')?.value || 'preview@candidate.io').trim();

    btn.disabled = true;
    clearAdminSimulator();
    setMsg('intGenStatusMsg', 'Starting interactive interview simulator…');
    try {
      let interviewSpec = window.currentGeneratedInterview;
      if (!matchesGeneratedInterview(interviewSpec, role, difficulty, count)) {
        setMsg('intGenStatusMsg', `Generating ${count} ${difficulty} questions for ${role} & launching simulator…`);
        const fresh = await apiFetch('/api/interview/generate-questions', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ role, difficulty, count }),
        });
        const freshQs = Array.isArray(fresh.questions) ? fresh.questions : [];
        interviewSpec = {
          requestedRole: role,
          role: fresh.role,
          difficulty: fresh.difficulty,
          count: Number(fresh.count || freshQs.length),
          engine: fresh.engine || 'Ready',
          questions: freshQs,
        };
        window.currentGeneratedInterview = interviewSpec;
        renderGeneratedQuestions(fresh);
      }

      const session = await apiFetch('/api/interview/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          role: interviewSpec.role,
          difficulty: interviewSpec.difficulty,
          count: interviewSpec.count,
          engine: interviewSpec.engine,
          questions: interviewSpec.questions,
          candidate_name,
          candidate_email,
        }),
      });
      renderAdminSimulator(session);
      setMsg(
        'intGenStatusMsg',
        `Simulator synced: ${session.job_role} (${session.difficulty}) · ${(session.questions || []).length} questions.`
      );
    } catch (err) {
      setMsg('intGenStatusMsg', err.message || 'Failed to start simulator.', true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('adminSimCompleteBtn')?.addEventListener('click', async () => {
    if (!activeAdminSession) return;
    const btn = document.getElementById('adminSimCompleteBtn');
    const ats_provider = document.getElementById('adminSimAtsSelect')?.value || 'greenhouse';
    btn.disabled = true;
    btn.textContent = 'Finalizing & Updating ATS…';
    try {
      const report = await apiFetch('/api/interview/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: activeAdminSession.session_id, ats_provider }),
      });
      setMsg('adminSimStatusMsg', `Report saved (${report['Overall Score']}% · ${report.Recommendation}) and pushed to ${ats_provider.toUpperCase()}.`);
      activeAdminSession = null;
      await loadAdminInterviewReports();
      if (window.loadAdminAtsTab) window.loadAdminAtsTab();
    } catch (err) {
      setMsg('adminSimStatusMsg', err.message || 'Failed to complete interview.', true);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Complete Interview & Push ATS Status';
    }
  });

  function openInterviewReportDrawer(reportId) {
    const rep = cachedInterviewReports.find(r => String(r.report_id) === String(reportId));
    if (!rep || !skillGapModal) return;
    skillGapModal.hidden = false;
    skillGapModalTitle.textContent = `${rep.Candidate || 'Candidate'} · Interview Report`;

    const matched = rep.matched_concepts || [];
    const missing = rep.missing_concepts || [];
    const breakdown = rep.question_breakdown || [];

    skillGapModalBody.innerHTML = `
      <div class="detail-info-grid">
        <div class="detail-info-item"><span>Job Role</span><strong>${escapeHtml(rep['Job Role'])} (${escapeHtml(rep.Difficulty)})</strong></div>
        <div class="detail-info-item"><span>Overall Score</span><strong class="mono" style="color:${rep['Overall Score'] >= 80 ? '#16A34A' : '#2563EB'}">${Number(rep['Overall Score']).toFixed(1)}% · ${escapeHtml(rep.Recommendation)}</strong></div>
      </div>

      <div style="margin-bottom:14px">
        <span class="metric-pill pill-sem">TECH: ${Number(rep.technical_score || 0).toFixed(1)}%</span>
        <span class="metric-pill pill-skill">CLARITY: ${Number(rep.clarity_score || 0).toFixed(1)}%</span>
        <span class="metric-pill pill-slate">COMP: ${Number(rep.completeness_score || 0).toFixed(1)}%</span>
        <span class="metric-pill pill-slate">ATS: ${escapeHtml((rep.ats_provider || 'sandbox').toUpperCase())}</span>
      </div>

      ${rep.ats_status ? `<div class="card" style="background:#EFF6FF;border-color:#BFDBFE;padding:12px 16px"><strong style="font-size:12.5px;color:#2563EB">ATS Status Updated:</strong> <span style="font-size:13px;color:#0F172A">${escapeHtml(rep.ats_status)}</span></div>` : ''}

      <div class="card">
        <div class="card-head"><h3>Concepts Covered (${matched.length})</h3></div>
        ${matched.length ? `<div class="chip-group">${matched.map(c => `<span class="skill-tag-match">&#x2713; ${escapeHtml(c)}</span>`).join('')}</div>` : `<p style="font-size:13px;color:#64748B;margin:0">No key concepts detected.</p>`}
      </div>

      <div class="card">
        <div class="card-head"><h3>Concept Gaps (${missing.length})</h3></div>
        ${missing.length ? `<div class="chip-group">${missing.map(c => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(c)}</span>`).join('')}</div>` : `<p style="font-size:13px;color:#15803D;margin:0">All expected concepts covered.</p>`}
      </div>

      <div class="card">
        <div class="card-head"><h3>Question-by-Question Evaluation</h3></div>
        <div class="entries-list">
          ${breakdown.map(item => `
            <div class="entry-card">
              <div class="entry-head">
                <strong>Q${item.question_id}. ${escapeHtml(item.question)}</strong>
                <span class="badge mono ${item.score >= 80 ? 'badge-ok' : (item.score >= 60 ? 'badge-admin' : 'badge-warn')}">${Number(item.score).toFixed(1)}%</span>
              </div>
              ${item.answer ? `<div class="entry-desc" style="color:#0F172A"><strong>Answer:</strong> ${escapeHtml(item.answer)}</div>` : ''}
              <div class="entry-sub" style="margin-top:6px"><strong>Feedback:</strong> ${escapeHtml(item.feedback)}</div>
            </div>
          `).join('')}
        </div>
      </div>

      <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:12px">
        <button type="button" class="btn-secondary btn-sm" id="printIntReportBtn">Print Report</button>
        <button type="button" class="btn btn-sm" id="downloadIntReportBtn">Download JSON</button>
      </div>
    `;

    document.getElementById('printIntReportBtn')?.addEventListener('click', () => window.print());
    document.getElementById('downloadIntReportBtn')?.addEventListener('click', () => {
      const slug = (rep.Candidate || 'candidate').toLowerCase().replace(/[^a-z0-9]+/g, '-');
      downloadJsonFile(`interview-report-${slug}.json`, rep);
    });
  }

  const DELETE_ICON_SVG = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>';

  window.activeInterviewAtsFilter = 'ALL';

  function filterInterviewReportsByProvider(reports, providerFilter = window.activeInterviewAtsFilter) {
    const active = normalizeAtsFilter(providerFilter);
    const list = Array.isArray(reports) ? reports : [];
    if (active === 'ALL') return list;
    return list.filter(r => normalizeAtsFilter(r.ats_provider || 'greenhouse') === active);
  }

  function updateInterviewFilterPillsUi() {
    const active = normalizeAtsFilter(window.activeInterviewAtsFilter);
    window.activeInterviewAtsFilter = active;
    document.querySelectorAll('#intProviderFilterPills .filter-pill').forEach(pill => {
      pill.classList.toggle('active', normalizeAtsFilter(pill.dataset.intAtsFilter) === active);
    });
  }

  function updateInterviewMetrics(reports, analytics = null) {
    const list = Array.isArray(reports) ? reports : [];
    const total = analytics?.total_interviews ?? list.length;
    const avg = analytics?.average_score ?? (
      list.length ? (list.reduce((acc, item) => acc + Number(item['Overall Score'] || 0), 0) / list.length) : 0
    );
    const strong = analytics?.strong_hires ?? list.filter(item => item.Recommendation === 'Strong Hire').length;
    const atsSent = analytics?.ats_updates_sent ?? list.filter(item => Boolean(item.ats_status)).length;

    setText('intMetricTotal', String(total));
    setText('intMetricAvg', `${Number(avg || 0).toFixed(1)}%`);
    setText('intMetricStrong', String(strong));
    setText('intMetricAts', String(atsSent));
  }

  function renderInterviewReportsList(reports) {
    const body = document.getElementById('interviewReportsBody');
    if (!body) return;

    if (!reports.length) {
      const active = normalizeAtsFilter(window.activeInterviewAtsFilter);
      const emptyMsg = active === 'ALL'
        ? 'No interview reports saved yet. Use "Start Simulator Preview" above or let candidates complete a mock interview.'
        : `No interview reports mapped to ${active} yet.`;
      body.innerHTML = `<div style="text-align:center;padding:28px;color:#64748B;font-size:13.5px">${escapeHtml(emptyMsg)}</div>`;
      return;
    }

    body.innerHTML = reports.map((r, idx) => {
      const score = Number(r['Overall Score'] || 0).toFixed(1);
      const rec = r.Recommendation || 'Hold';
      const fitCls = rec === 'Strong Hire' ? 'fit-strong' : (rec === 'Hire' ? 'fit-moderate' : 'fit-low');
      const matched = (r.matched_concepts || []).slice(0, 4).map(c => `<span class="skill-tag-match">&#x2713; ${escapeHtml(c)}</span>`).join('');
      const missing = (r.missing_concepts || []).slice(0, 3).map(c => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(c)}</span>`).join('');
      const hasProfile = Boolean(r.candidate_id || (r.candidate_email && !String(r.candidate_email).endsWith('@candidate.io')));

      return `
        <div class="leaderboard-row leaderboard-row-interview" data-report-row="${escapeHtml(r.report_id)}" data-report-ats="${escapeHtml(String(r.ats_provider || 'GREENHOUSE').toUpperCase())}">
          <div class="lb-rank">#${idx + 1}</div>
          <div>
            <div class="lb-name">
              <a href="#" data-inspect-cand-id="${escapeHtml(r.candidate_id || '')}" data-inspect-cand-email="${escapeHtml(r.candidate_email || '')}" data-inspect-cand-name="${escapeHtml(r.Candidate || 'Candidate')}" style="color:inherit;text-decoration:none;border-bottom:1px dashed #CBD5E1" title="Inspect candidate profile">${escapeHtml(r.Candidate)}</a>
            </div>
            <div class="lb-sub">${escapeHtml(r.candidate_email || r['Job Role'])} • ${escapeHtml(r['Job Role'])} (${escapeHtml(r.Difficulty)})</div>
          </div>
          <div>
            <div class="lb-score-val">${score}%</div>
            <span class="lb-fit-label ${fitCls}">${escapeHtml(rec)}</span>
          </div>
          <div class="lb-pills-grid">
            <span class="metric-pill pill-sem">TECH: ${Number(r.technical_score || 0).toFixed(1)}%</span>
            <span class="metric-pill pill-skill">CLARITY: ${Number(r.clarity_score || 0).toFixed(1)}%</span>
            <span class="metric-pill pill-slate">COMP: ${Number(r.completeness_score || 0).toFixed(1)}%</span>
            <span class="metric-pill pill-slate">ATS: ${escapeHtml((r.ats_provider || 'GREENHOUSE').toUpperCase())}</span>
          </div>
          <div class="lb-skills-wrap">${matched}${missing}</div>
          <div class="lb-action-group">
            ${hasProfile ? `<button type="button" class="btn-secondary btn-sm" data-inspect-cand-id="${escapeHtml(r.candidate_id || '')}" data-inspect-cand-email="${escapeHtml(r.candidate_email || '')}" data-inspect-cand-name="${escapeHtml(r.Candidate || 'Candidate')}" style="height:36px;padding:0 12px">Inspect Profile</button>` : ''}
            <button type="button" class="lb-action-btn" data-open-int-report="${escapeHtml(r.report_id)}">View Interview Report</button>
            <button type="button" class="btn-delete btn-delete-report" data-delete-int-report="${escapeHtml(r.report_id)}" title="Delete report and candidate profile">${DELETE_ICON_SVG} Delete</button>
          </div>
        </div>
      `;
    }).join('');

    body.querySelectorAll('[data-inspect-cand-id]').forEach(el => {
      el.addEventListener('click', (e) => {
        e.preventDefault();
        if (typeof window.openCandidateProfileByIdOrEmail === 'function') {
          window.openCandidateProfileByIdOrEmail(
            el.dataset.inspectCandId,
            el.dataset.inspectCandEmail,
            el.dataset.inspectCandName,
          );
        }
      });
    });

    body.querySelectorAll('button[data-open-int-report]').forEach(btn => {
      btn.addEventListener('click', () => openInterviewReportDrawer(btn.dataset.openIntReport));
    });

    body.querySelectorAll('button[data-delete-int-report]').forEach(btn => {
      btn.addEventListener('click', () => handleDeleteInterviewReport(btn.dataset.deleteIntReport, btn));
    });
  }

  function applyInterviewProviderFilter(providerFilter = window.activeInterviewAtsFilter) {
    window.activeInterviewAtsFilter = normalizeAtsFilter(providerFilter);
    updateInterviewFilterPillsUi();
    const filtered = filterInterviewReportsByProvider(cachedInterviewReports, window.activeInterviewAtsFilter);
    updateInterviewMetrics(filtered);
    renderInterviewReportsList(filtered);
  }

  document.querySelectorAll('#intProviderFilterPills .filter-pill').forEach(pill => {
    pill.addEventListener('click', () => applyInterviewProviderFilter(pill.dataset.intAtsFilter));
  });

  function handleDeleteInterviewReport(reportId, triggerBtn) {
    const rep = cachedInterviewReports.find(r => String(r.report_id) === String(reportId));
    if (!rep) return;

    const candName = rep.Candidate || 'Candidate';
    const candEmail = (rep.candidate_email || '').trim();
    const roleLabel = rep['Job Role'] ? ` (${rep['Job Role']})` : '';
    const identity = candEmail ? `${candName} (${candEmail})${roleLabel}` : `${candName}${roleLabel}`;
    const message = `Delete interview report and candidate profile for ${identity}? This cannot be undone.`;

    const executeDelete = async () => {
      const originalHtml = triggerBtn ? triggerBtn.innerHTML : '';
      if (triggerBtn) {
        triggerBtn.disabled = true;
        triggerBtn.textContent = 'Deleting…';
      }
      try {
        const params = new URLSearchParams();
        if (rep.candidate_id) params.set('candidate_id', rep.candidate_id);
        if (candEmail) params.set('candidate_email', candEmail);
        const qs = params.toString() ? `?${params.toString()}` : '';
        const res = await apiFetch(`/api/admin/interview-reports/${encodeURIComponent(reportId)}${qs}`, {
          method: 'DELETE',
        });

        const rowEl = document.querySelector(`#interviewReportsBody [data-report-row="${CSS.escape(String(reportId))}"]`);
        if (rowEl) {
          rowEl.style.transition = 'opacity 0.18s ease';
          rowEl.style.opacity = '0';
        }

        cachedInterviewReports = cachedInterviewReports.filter(r => String(r.report_id) !== String(reportId));
        const filteredAfterDel = filterInterviewReportsByProvider(cachedInterviewReports);
        updateInterviewMetrics(filteredAfterDel);

        setTimeout(() => {
          renderInterviewReportsList(filteredAfterDel);
        }, rowEl ? 160 : 0);

        if (typeof window.syncDeletedCandidateFromCaches === 'function') {
          window.syncDeletedCandidateFromCaches(res.deleted_candidate_id || null);
        }
      } catch (err) {
        if (triggerBtn) {
          triggerBtn.disabled = false;
          triggerBtn.innerHTML = originalHtml;
        }
        throw err;
      }
    };

    if (typeof window.openAdminDeleteModal === 'function') {
      window.openAdminDeleteModal({
        title: 'Delete Interview Report',
        message,
        confirmLabel: 'Delete Report',
        onConfirm: executeDelete,
      });
    } else if (window.confirm(message)) {
      executeDelete().catch(err => setMsg('intGenStatusMsg', err.message || 'Delete failed.', true));
    }
  }

  async function loadAdminInterviewReports() {
    const body = document.getElementById('interviewReportsBody');
    if (!body) return;
    body.innerHTML = `<div style="padding:20px"><div class="skeleton" style="height:48px"></div></div>`;

    try {
      const data = await apiFetch('/api/interview/reports');
      const reports = data.reports || [];
      cachedInterviewReports = reports;

      applyInterviewProviderFilter(window.activeInterviewAtsFilter);
    } catch (err) {
      body.innerHTML = `<div style="text-align:center;padding:24px;color:var(--danger)">Failed to load interview reports: ${escapeHtml(err.message)}</div>`;
    }
  }

  document.getElementById('refreshInterviewReportsBtn')?.addEventListener('click', loadAdminInterviewReports);

  // ── ATS INTEGRATIONS TAB ──────────────────────────────────────────────────
  window.activeAtsFilter = 'ALL';

  const ATS_FILTER_LABELS = {
    ALL: 'All Providers',
    GREENHOUSE: 'Greenhouse Only',
    LEVER: 'Lever Only',
    ZOHO: 'Zoho Recruit Only',
    WORKDAY: 'Workday Only',
  };

  function normalizeAtsFilter(raw) {
    const clean = String(raw || '').trim().toUpperCase();
    if (!clean || clean === 'ALL') return 'ALL';
    if (clean === 'ZOHO RECRUIT') return 'ZOHO';
    if (['GREENHOUSE', 'LEVER', 'ZOHO', 'WORKDAY'].includes(clean)) return clean;
    return 'ALL';
  }

  function updateAtsFilterPillsUi() {
    const active = normalizeAtsFilter(window.activeAtsFilter);
    window.activeAtsFilter = active;
    setText('atsActiveFilterBadge', `Showing: ${ATS_FILTER_LABELS[active] || 'All Providers'}`);

    document.querySelectorAll('#atsFilterPills .filter-pill').forEach(pill => {
      const isMatch = normalizeAtsFilter(pill.dataset.atsFilter) === active;
      pill.classList.toggle('active', isMatch);
    });

    document.querySelectorAll('#atsProvidersGrid .metric-card').forEach(card => {
      const cardProv = normalizeAtsFilter(card.dataset.atsProvider);
      const isHighlighted = active !== 'ALL' && cardProv === active;
      card.style.borderColor = isHighlighted ? '#2563EB' : '';
      card.style.boxShadow = isHighlighted ? '0 0 0 2px rgba(37, 99, 235, 0.14)' : '';
    });
  }

  function renderAtsProviders(providers) {
    const grid = document.getElementById('atsProvidersGrid');
    if (!grid) return;
    const active = normalizeAtsFilter(window.activeAtsFilter);

    grid.innerHTML = (providers || []).map(p => {
      const isSelected = active !== 'ALL' && normalizeAtsFilter(p.provider) === active;
      return `
        <div class="metric-card" data-ats-provider="${escapeHtml(String(p.provider || '').toUpperCase())}" style="${isSelected ? 'border-color:#2563EB;box-shadow:0 0 0 2px rgba(37,99,235,0.14)' : ''}">
          <div class="metric-top">
            <strong style="font-size:15px;color:#0F172A">${escapeHtml(p.display_name)}</strong>
            <span class="badge ${p.is_live ? 'badge-ok' : 'badge-admin'}">${escapeHtml(p.mode)}</span>
          </div>
          <div>
            <div class="metric-value mono">${p.synced_count ?? 0}</div>
            <div class="metric-sub">Sync &amp; interview events</div>
          </div>
          <button type="button" class="btn btn-sm" data-ats-sync="${escapeHtml(p.provider)}" style="width:100%">Sync Candidates</button>
        </div>
      `;
    }).join('');

    grid.querySelectorAll('button[data-ats-sync]').forEach(btn => {
      btn.addEventListener('click', () => syncProvider(btn.dataset.atsSync, btn));
    });
  }

  function renderAtsSyncedCandidates(candidates) {
    const tbody = document.getElementById('atsSyncedCandidatesTbody');
    if (!tbody) return;
    const active = normalizeAtsFilter(window.activeAtsFilter);
    const filtered = (candidates || []).filter(c => (
      active === 'ALL' || String(c.provider || '').trim().toUpperCase() === active
    ));

    setText('atsSyncedCountBadge', `${filtered.length} candidate${filtered.length === 1 ? '' : 's'}`);

    if (!filtered.length) {
      const scope = active === 'ALL' ? 'any ATS provider' : active;
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted)">No synced candidates found for ${escapeHtml(scope)} yet. Click "Sync Candidates" above to import.</td></tr>`;
      return;
    }

    tbody.innerHTML = filtered.map(c => {
      const skillChips = (c.skills || []).slice(0, 6).map(s => `<span class="skill-chip">${escapeHtml(s)}</span>`).join('');
      const stLower = String(c.status || '').toLowerCase();
      const badgeCls = stLower === 'imported' ? 'badge-ok' : 'badge-admin';
      return `
        <tr data-ats-row-provider="${escapeHtml(String(c.provider || '').toUpperCase())}">
          <td><span class="badge badge-admin">${escapeHtml(String(c.provider || '').toUpperCase())}</span></td>
          <td>
            <strong>${c.candidate_id || c.email ? `<a href="#" data-ats-inspect-id="${escapeHtml(c.candidate_id || '')}" data-ats-inspect-email="${escapeHtml(c.email || '')}" data-ats-inspect-name="${escapeHtml(c.name || 'Candidate')}" style="color:inherit;text-decoration:none;border-bottom:1px dashed #CBD5E1">${escapeHtml(c.name || '—')}</a>` : escapeHtml(c.name || '—')}</strong>
            ${c.email ? `<div style="font-size:12px;color:var(--text-muted)">${escapeHtml(c.email)}</div>` : ''}
          </td>
          <td style="font-size:13px;color:#0F172A;font-weight:500">${escapeHtml(c.role || 'Candidate')}</td>
          <td><div class="chip-group">${skillChips || '<span style="font-size:12px;color:var(--text-muted)">—</span>'}</div></td>
          <td><span class="badge ${badgeCls}">${escapeHtml(c.status || 'Synced')}</span></td>
          <td style="font-size:12.5px;color:var(--text-muted);white-space:nowrap">${c.synced_at ? formatDateTime(c.synced_at) : 'Just now'}</td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('[data-ats-inspect-id]').forEach(el => {
      el.addEventListener('click', (e) => {
        e.preventDefault();
        if (typeof window.openCandidateProfileByIdOrEmail === 'function') {
          window.openCandidateProfileByIdOrEmail(
            el.dataset.atsInspectId,
            el.dataset.atsInspectEmail,
            el.dataset.atsInspectName,
          );
        }
      });
    });
  }

  function renderAtsLogs(logs) {
    const tbody = document.getElementById('atsLogsTbody');
    if (!tbody) return;
    const active = normalizeAtsFilter(window.activeAtsFilter);
    const filtered = (logs || []).filter(log => (
      active === 'ALL' || String(log.provider || '').trim().toUpperCase() === active
    ));

    if (!filtered.length) {
      const scope = active === 'ALL' ? 'any ATS provider' : active;
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted)">No ATS sync or status update logs yet for ${escapeHtml(scope)}.</td></tr>`;
      return;
    }

    tbody.innerHTML = filtered.map(log => `
      <tr data-ats-log-provider="${escapeHtml(String(log.provider || '').toUpperCase())}">
        <td style="font-size:12.5px;color:var(--text-muted);white-space:nowrap">${formatDateTime(log.created_at)}</td>
        <td><span class="badge badge-admin">${escapeHtml(String(log.provider || '').toUpperCase())}</span></td>
        <td style="font-weight:600;color:#0F172A">${escapeHtml(log.action)}</td>
        <td>
          <strong>${escapeHtml(log.candidate_name || '—')}</strong>
          ${log.candidate_email ? `<div style="font-size:12px;color:var(--text-muted)">${escapeHtml(log.candidate_email)}</div>` : ''}
        </td>
        <td style="font-size:13px">${escapeHtml(log.status_pushed || '—')}</td>
        <td><span class="badge ${log.result === 'success' ? 'badge-ok' : 'badge-err'}">${escapeHtml(log.result)} · ${escapeHtml(log.mode || 'sandbox')}</span></td>
      </tr>
    `).join('');
  }

  async function syncProvider(provider, triggerBtn = null) {
    const nextFilter = normalizeAtsFilter(provider);
    window.activeAtsFilter = nextFilter;
    updateAtsFilterPillsUi();

    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = 'Syncing…';
    }
    setMsg('atsSyncStatusMsg', `Synchronizing candidates from ${provider.toUpperCase()}…`);
    try {
      const res = await apiFetch(`/api/ats/sync/${encodeURIComponent(provider)}`, { method: 'POST' });
      window.activeAtsFilter = normalizeAtsFilter(res.active_filter || provider);
      updateAtsFilterPillsUi();

      if (Array.isArray(res.providers_status)) {
        renderAtsProviders(res.providers_status);
      }
      if (Array.isArray(res.synced_candidates)) {
        renderAtsSyncedCandidates(res.synced_candidates);
      }

      setMsg(
        'atsSyncStatusMsg',
        `Synced ${res.total_fetched} record(s) from ${provider.toUpperCase()}: ${res.total_imported} newly imported, ${res.total_skipped_duplicates} duplicate(s) skipped.`
      );
      if (typeof loaded === 'object') {
        loaded.dashboard = false;
        loaded.candidates = false;
        if (typeof loadOverview === 'function') loadOverview();
      }
      await loadAdminAtsTab(window.activeAtsFilter, res.synced_candidates);
    } catch (err) {
      setMsg('atsSyncStatusMsg', err.message || 'ATS sync failed.', true);
    } finally {
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = provider === 'all' ? 'Sync All ATS' : 'Sync Candidates';
      }
    }
  }

  async function loadAdminAtsTab(filterOverride = null, immediateCandidates = null) {
    const grid = document.getElementById('atsProvidersGrid');
    const tbody = document.getElementById('atsLogsTbody');
    if (!grid || !tbody) return;

    if (filterOverride !== null && filterOverride !== undefined && typeof filterOverride !== 'object') {
      window.activeAtsFilter = normalizeAtsFilter(filterOverride);
    }
    updateAtsFilterPillsUi();

    const active = window.activeAtsFilter;
    const providerQuery = active === 'ALL' ? 'all' : active.toLowerCase();

    try {
      const data = await apiFetch(`/api/ats/overview?provider=${encodeURIComponent(providerQuery)}&limit=50`);
      const providers = data.providers || [];
      const logs = data.logs || [];
      const synced = Array.isArray(immediateCandidates) && immediateCandidates.length
        ? immediateCandidates
        : (data.synced_candidates || []);

      renderAtsProviders(providers);
      renderAtsSyncedCandidates(synced);
      renderAtsLogs(logs);
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load ATS logs: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  document.querySelectorAll('#atsFilterPills .filter-pill').forEach(pill => {
    pill.addEventListener('click', () => {
      window.activeAtsFilter = normalizeAtsFilter(pill.dataset.atsFilter);
      loadAdminAtsTab(window.activeAtsFilter);
    });
  });

  document.getElementById('syncAllAtsBtn')?.addEventListener('click', (e) => syncProvider('all', e.currentTarget));
  document.getElementById('refreshAtsLogsBtn')?.addEventListener('click', () => loadAdminAtsTab(window.activeAtsFilter));

  window.loadAdminInterviewTab = loadAdminInterviewReports;
  window.loadAdminAtsTab = loadAdminAtsTab;
})();
