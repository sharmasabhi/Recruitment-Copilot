/* global apiFetch, escapeHtml, formatDateTime */

'use strict';

(function initMilestone3Candidate() {
  let activeSession = null;
  let answeredSet = new Set();

  function setMsg(id, msg, isErr = false) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = msg || '';
    el.className = msg ? `msg ${isErr ? 'msg-error' : 'msg-ok'}` : 'msg';
  }

  function updateProgress() {
    const badge = document.getElementById('candSimProgressBadge');
    if (!badge || !activeSession) return;
    const total = (activeSession.questions || []).length;
    badge.textContent = `${answeredSet.size} / ${total} Answered`;
  }

  function renderSession(session) {
    activeSession = session;
    answeredSet = new Set();
    const card = document.getElementById('candSimSessionCard');
    const wrap = document.getElementById('candSimQuestionsWrap');
    const meta = document.getElementById('candSimSessionMeta');
    const eng = document.getElementById('candSimEngineBadge');
    if (!card || !wrap) return;

    card.hidden = false;
    const qTotal = (session.questions || []).length;
    if (meta) {
      meta.textContent = `${session.job_role} (${session.difficulty}) · ${qTotal} Question${qTotal === 1 ? '' : 's'} · Session ${session.session_id.slice(0, 8)}`;
    }
    if (eng) eng.textContent = `Engine: ${session.engine || 'Ready'}`;
    setMsg('candSimCompleteStatus', '');
    updateProgress();

    wrap.innerHTML = (session.questions || []).map(q => `
      <div class="entry-card" style="background:#FFFFFF">
        <div class="entry-head">
          <div>
            <strong>Q${q.id}. ${escapeHtml(q.question)}</strong>
            <div class="entry-sub">${escapeHtml(q.category || 'Technical')} · ${escapeHtml(q.difficulty || session.difficulty)}</div>
          </div>
          <span class="badge badge-muted" id="candSimScore-${q.id}">Not Answered</span>
        </div>
        <div class="field" style="margin:10px 0 8px">
          <textarea id="candSimAns-${q.id}" rows="3" style="min-height:80px" placeholder="Write your response explaining your approach, architecture, and tradeoffs…"></textarea>
        </div>
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
          <button type="button" class="btn-secondary btn-sm" data-cand-submit-q="${q.id}">Submit &amp; Evaluate Answer</button>
          <span id="candSimFb-${q.id}" style="font-size:12.5px;color:#475569"></span>
        </div>
        <div class="chip-group" id="candSimChips-${q.id}" style="margin-top:8px"></div>
      </div>
    `).join('');

    wrap.querySelectorAll('button[data-cand-submit-q]').forEach(btn => {
      btn.addEventListener('click', async () => {
        if (!activeSession) return;
        const qid = Number(btn.dataset.candSubmitQ);
        const ans = (document.getElementById(`candSimAns-${qid}`)?.value || '').trim();
        if (!ans) {
          setMsg('candSimCompleteStatus', `Please type an answer for Q${qid} first.`, true);
          return;
        }
        btn.disabled = true;
        btn.textContent = 'Evaluating…';
        try {
          const res = await apiFetch('/api/interview/submit-answer', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: activeSession.session_id, question_id: qid, answer: ans }),
          });
          answeredSet.add(qid);
          updateProgress();
          const ev = res.evaluation || {};
          const badge = document.getElementById(`candSimScore-${qid}`);
          if (badge) {
            badge.textContent = `${Number(ev.score || 0).toFixed(1)}%`;
            badge.className = `badge mono ${ev.score >= 80 ? 'badge-ok' : (ev.score >= 60 ? 'badge-admin' : 'badge-warn')}`;
          }
          const fbEl = document.getElementById(`candSimFb-${qid}`);
          if (fbEl) fbEl.textContent = ev.feedback || '';
          const chips = document.getElementById(`candSimChips-${qid}`);
          if (chips) {
            const mHtml = (ev.matched_concepts || []).map(c => `<span class="skill-tag-match">&#x2713; ${escapeHtml(c)}</span>`).join('');
            const xHtml = (ev.missing_concepts || []).map(c => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(c)}</span>`).join('');
            chips.innerHTML = mHtml + xHtml;
          }
          setMsg('candSimCompleteStatus', '');
        } catch (err) {
          setMsg('candSimCompleteStatus', err.message || 'Evaluation failed.', true);
        } finally {
          btn.disabled = false;
          btn.textContent = 'Submit & Evaluate Answer';
        }
      });
    });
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

  bindQuestionCountGuard('candSimCount');

  document.getElementById('candSimStartBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('candSimStartBtn');
    const role = document.getElementById('candSimRole')?.value || 'Data Scientist';
    const difficulty = document.getElementById('candSimDifficulty')?.value || 'Medium';
    const countInput = document.getElementById('candSimCount');
    const count = clampQuestionCount(countInput?.value, 5);
    if (countInput) countInput.value = String(count);

    btn.disabled = true;
    activeSession = null;
    answeredSet = new Set();
    const simCard = document.getElementById('candSimSessionCard');
    const simWrap = document.getElementById('candSimQuestionsWrap');
    if (simCard) simCard.hidden = true;
    if (simWrap) simWrap.innerHTML = '';
    setMsg('candSimStatus', `Starting ${difficulty} ${role} mock interview (${count} questions)…`);
    try {
      const generated = await apiFetch('/api/interview/generate-questions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role, difficulty, count }),
      });
      const qs = Array.isArray(generated.questions) ? generated.questions : [];
      window.currentCandidateGeneratedInterview = {
        role: generated.role,
        difficulty: generated.difficulty,
        count: Number(generated.count || qs.length),
        engine: generated.engine || 'Ready',
        questions: qs,
      };
      const session = await apiFetch('/api/interview/start-interview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          role: generated.role,
          difficulty: generated.difficulty,
          count: Number(generated.count || qs.length),
          engine: generated.engine,
          questions: qs,
        }),
      });
      renderSession(session);
      setMsg(
        'candSimStatus',
        `Mock interview ready: ${session.job_role} (${session.difficulty}) · ${(session.questions || []).length} questions.`
      );
    } catch (err) {
      setMsg('candSimStatus', err.message || 'Could not start mock interview.', true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('candSimCompleteBtn')?.addEventListener('click', async () => {
    if (!activeSession) return;
    const btn = document.getElementById('candSimCompleteBtn');
    btn.disabled = true;
    btn.textContent = 'Generating Report…';
    try {
      const report = await apiFetch('/api/interview/final-report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: activeSession.session_id }),
      });
      setMsg('candSimCompleteStatus', `Interview completed! Score: ${report['Overall Score']}% (${report.Recommendation}).`);
      activeSession = null;
      await loadCandidateReports();
    } catch (err) {
      setMsg('candSimCompleteStatus', err.message || 'Failed to finalize interview.', true);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Complete Interview & View Report';
    }
  });

  async function loadCandidateReports() {
    const wrap = document.getElementById('candSimReportsWrap');
    if (!wrap) return;
    wrap.innerHTML = `<div class="skeleton" style="height:64px"></div>`;
    try {
      const data = await apiFetch('/api/interview/reports');
      const reports = data.reports || [];
      if (!reports.length) {
        wrap.innerHTML = `<div class="empty-state" style="padding:24px"><p style="margin:0">You have not completed any mock interviews yet. Start a session above to see your score and feedback.</p></div>`;
        return;
      }

      wrap.innerHTML = `<div class="entries-list">${reports.map(r => {
        const matched = (r.matched_concepts || []).slice(0, 5).map(c => `<span class="skill-tag-match">&#x2713; ${escapeHtml(c)}</span>`).join('');
        const missing = (r.missing_concepts || []).slice(0, 4).map(c => `<span class="skill-tag-miss">&#x2715; ${escapeHtml(c)}</span>`).join('');
        const rec = r.Recommendation || 'Hold';
        const badgeCls = rec === 'Strong Hire' ? 'badge-ok' : (rec === 'Hire' ? 'badge-admin' : 'badge-warn');
        return `
          <div class="entry-card" style="background:#FFFFFF">
            <div class="entry-head">
              <div>
                <strong>${escapeHtml(r['Job Role'])} (${escapeHtml(r.Difficulty)})</strong>
                <div class="entry-sub">${formatDateTime(r.timestamp)}</div>
              </div>
              <div style="display:flex;align-items:center;gap:8px">
                <span class="mono" style="font-size:15px;font-weight:700">${Number(r['Overall Score']).toFixed(1)}%</span>
                <span class="badge ${badgeCls}">${escapeHtml(rec)}</span>
              </div>
            </div>
            <div style="margin:8px 0">
              <span class="metric-pill pill-sem">TECH: ${Number(r.technical_score || 0).toFixed(1)}%</span>
              <span class="metric-pill pill-skill">CLARITY: ${Number(r.clarity_score || 0).toFixed(1)}%</span>
              <span class="metric-pill pill-slate">COMP: ${Number(r.completeness_score || 0).toFixed(1)}%</span>
            </div>
            <div class="chip-group" style="margin-top:6px">${matched}${missing}</div>
          </div>
        `;
      }).join('')}</div>`;
    } catch (err) {
      wrap.innerHTML = `<p class="msg msg-error">Failed to load reports: ${escapeHtml(err.message)}</p>`;
    }
  }

  document.getElementById('candSimRefreshReportsBtn')?.addEventListener('click', loadCandidateReports);
  window.loadCandidateInterviewTab = loadCandidateReports;
})();
