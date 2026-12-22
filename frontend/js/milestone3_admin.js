/* global apiFetch, escapeHtml, formatDateTime, setText, skillGapModal, skillGapModalTitle, skillGapModalBody, downloadJsonFile, loaded, loadOverview */

'use strict';

(function initMilestone3Admin() {
  let cachedInterviewReports = [];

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
              ${item.question_type === 'mcq'
                ? `<div class="entry-desc" style="color:#0F172A"><strong>Selected:</strong> ${escapeHtml(item.selected_option || item.answer || 'None')} · <strong>Correct Answer:</strong> ${escapeHtml(item.correct_option || '—')}</div>`
                : (item.answer ? `<div class="entry-desc" style="color:#0F172A"><strong>Answer:</strong> ${escapeHtml(item.answer)}</div>` : '')}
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

  function normalizeAtsFilter(raw) {
    const val = String(raw || '').trim().toUpperCase();
    if (!val || val === 'ALL') return 'ALL';
    if (val === 'ZOHO RECRUIT') return 'ZOHO';
    return val;
  }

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
      const hasProfileInspect = typeof window.openCandidateProfileByIdOrEmail === 'function';
      const canInspect = hasProfileInspect && (r.candidate_id || r.candidate_email);
      return `
        <div class="leaderboard-row leaderboard-row-interview" data-report-row="${escapeHtml(r.report_id)}" data-report-ats="${escapeHtml(String(r.ats_provider || 'GREENHOUSE').toUpperCase())}">
          <div class="lb-rank">#${idx + 1}</div>
          <div>
            <div class="lb-name">${escapeHtml(r.Candidate)}</div>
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
            ${canInspect ? `<button type="button" class="btn-secondary btn-sm" data-inspect-int-cid="${escapeHtml(r.candidate_id || '')}" data-inspect-int-email="${escapeHtml(r.candidate_email || '')}" data-inspect-int-name="${escapeHtml(r.Candidate || 'Candidate')}">Inspect Profile</button>` : ''}
            <button type="button" class="lb-action-btn" data-open-int-report="${escapeHtml(r.report_id)}">View Interview Report</button>
            <button type="button" class="btn-delete btn-delete-report" data-delete-int-report="${escapeHtml(r.report_id)}" title="Delete report and candidate profile">${DELETE_ICON_SVG} Delete</button>
          </div>
        </div>
      `;
    }).join('');

    body.querySelectorAll('button[data-inspect-int-cid]').forEach(btn => {
      btn.addEventListener('click', () => {
        window.openCandidateProfileByIdOrEmail?.(
          btn.dataset.inspectIntCid,
          btn.dataset.inspectIntEmail,
          btn.dataset.inspectIntName,
        );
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
      executeDelete().catch(err => window.alert(err.message || 'Delete failed.'));
    }
  }

  async function loadAdminInterviewReports({ manualRefresh = false } = {}) {
    const body = document.getElementById('interviewReportsBody');
    const refreshBtn = document.getElementById('refreshInterviewReportsBtn');
    if (!body) return;
    if (manualRefresh && refreshBtn) {
      refreshBtn.disabled = true;
      refreshBtn.textContent = 'Refreshing...';
    } else {
      body.innerHTML = `<div style="padding:20px"><div class="skeleton" style="height:48px"></div></div>`;
    }

    try {
      const data = await apiFetch(`/api/interview/reports?t=${Date.now()}`, { cache: 'no-store' });
      const reports = data.reports || [];
      cachedInterviewReports = reports;

      applyInterviewProviderFilter(window.activeInterviewAtsFilter);
    } catch (err) {
      body.innerHTML = `<div style="text-align:center;padding:24px;color:var(--danger)">Failed to load interview reports: ${escapeHtml(err.message)}</div>`;
    } finally {
      if (refreshBtn) {
        refreshBtn.disabled = false;
        refreshBtn.textContent = 'Refresh Reports';
      }
    }
  }

  document.getElementById('refreshInterviewReportsBtn')?.addEventListener('click', () => {
    loadAdminInterviewReports({ manualRefresh: true });
  });

  window.loadAdminInterviewTab = loadAdminInterviewReports;
})();
