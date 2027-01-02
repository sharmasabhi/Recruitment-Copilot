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

  function questionTypeLabel(qtype) {
    const v = String(qtype || 'open_ended').toLowerCase();
    if (v === 'mcq') return 'MCQ';
    if (v === 'mixed') return 'Mixed';
    return 'Open-Ended';
  }

  function detectReportFormat(report) {
    if (report && report.question_type) {
      return questionTypeLabel(report.question_type);
    }
    const items = Array.isArray(report?.question_breakdown) ? report.question_breakdown : [];
    if (!items.length) return 'Open-Ended';
    const mcqCount = items.filter(it => String(it?.question_type || '').toLowerCase() === 'mcq').length;
    if (mcqCount === items.length) return 'MCQ';
    if (mcqCount > 0) return 'Mixed';
    return 'Open-Ended';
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
    if (!card || !wrap) return;

    card.hidden = false;
    const qTotal = (session.questions || []).length;
    const sessionFmt = questionTypeLabel(session.question_type);
    if (meta) {
      meta.textContent = `${session.job_role} (${session.difficulty}) · ${sessionFmt} · ${qTotal} Question${qTotal === 1 ? '' : 's'} · Session ${session.session_id.slice(0, 8)}`;
    }
    setMsg('candSimCompleteStatus', '');
    updateProgress();

    wrap.innerHTML = (session.questions || []).map(q => {
      const isMcq = q.question_type === 'mcq' && q.options && typeof q.options === 'object';
      const inputHtml = isMcq
        ? `
          <div class="mcq-sim-options">
            ${['A', 'B', 'C', 'D'].map(letter => {
              const optText = q.options[letter] || '';
              if (!optText) return '';
              return `
                <label class="mcq-sim-choice" data-cand-choice-q="${q.id}" data-cand-choice-opt="${escapeHtml(letter)}">
                  <input type="radio" name="candSimMcq-${q.id}" value="${escapeHtml(letter)}">
                  <span><strong>${escapeHtml(letter)}.</strong> ${escapeHtml(optText)}</span>
                </label>
              `;
            }).join('')}
          </div>
        `
        : `
          <div class="field" style="margin:10px 0 8px">
            <textarea id="candSimAns-${q.id}" rows="3" style="min-height:80px" placeholder="Write your response explaining your approach, architecture, and tradeoffs…"></textarea>
          </div>
        `;

      return `
        <div class="entry-card" id="candSimCard-${q.id}" style="background:#FFFFFF">
          <div class="entry-head">
            <div>
              <strong>Q${q.id}. ${escapeHtml(q.question)}</strong>
              <div class="entry-sub">${escapeHtml(q.category || 'Technical')} · ${escapeHtml(q.difficulty || session.difficulty)}${isMcq ? ' · Multiple Choice (A–D)' : ''}</div>
            </div>
            <span class="badge badge-muted" id="candSimScore-${q.id}">Not Answered</span>
          </div>
          ${inputHtml}
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:14px">
            <button type="button" class="btn-secondary btn-sm" data-cand-submit-q="${q.id}" data-is-mcq="${isMcq ? '1' : '0'}">${isMcq ? 'Submit Answer' : 'Submit &amp; Evaluate Answer'}</button>
            <span id="candSimFb-${q.id}" style="font-size:12.5px;color:#475569"></span>
          </div>
          <div id="candSimMcqResult-${q.id}" hidden style="margin-top:10px;padding:10px 12px;border-radius:8px;border:1px solid #E2E8F0;background:#F8FAFC"></div>
          <div class="chip-group" id="candSimChips-${q.id}" style="margin-top:8px"></div>
        </div>
      `;
    }).join('');

    wrap.querySelectorAll('input[type="radio"][name^="candSimMcq-"]').forEach(radio => {
      radio.addEventListener('change', () => {
        const groupName = radio.name;
        wrap.querySelectorAll(`input[type="radio"][name="${groupName}"]`).forEach(r => {
          r.closest('.mcq-sim-choice')?.classList.toggle('is-selected', r.checked);
        });
      });
    });

    wrap.querySelectorAll('button[data-cand-submit-q]').forEach(btn => {
      btn.addEventListener('click', async () => {
        if (!activeSession) return;
        const qid = Number(btn.dataset.candSubmitQ);
        const isMcq = btn.dataset.isMcq === '1';
        const ans = isMcq
          ? (wrap.querySelector(`input[name="candSimMcq-${qid}"]:checked`)?.value || '')
          : (document.getElementById(`candSimAns-${qid}`)?.value || '').trim();
        if (!ans) {
          setMsg(
            'candSimCompleteStatus',
            isMcq ? `Please select an option (A–D) for Q${qid} first.` : `Please type an answer for Q${qid} first.`,
            true
          );
          return;
        }
        btn.disabled = true;
        btn.textContent = isMcq ? 'Grading…' : 'Evaluating…';
        try {
          const res = await apiFetch('/api/interview/submit-answer', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: activeSession.session_id, question_id: qid, answer: ans }),
          });
          answeredSet.add(qid);
          updateProgress();
          const cardEl = document.getElementById(`candSimCard-${qid}`);
          if (cardEl) cardEl.style.borderColor = '';
          const ev = res.evaluation || {};
          const badge = document.getElementById(`candSimScore-${qid}`);
          const fbEl = document.getElementById(`candSimFb-${qid}`);
          const mcqBox = document.getElementById(`candSimMcqResult-${qid}`);

          if (isMcq || ev.question_type === 'mcq') {
            if (badge) {
              badge.textContent = ev.is_correct ? 'Correct · 100%' : 'Incorrect · 0%';
              badge.className = `badge mono ${ev.is_correct ? 'badge-ok' : 'badge-warn'}`;
            }
            if (fbEl) fbEl.textContent = '';
            if (mcqBox) {
              const statusBadge = ev.is_correct
                ? '<span class="badge badge-ok" style="margin-right:8px">Correct</span>'
                : '<span class="badge badge-warn" style="margin-right:8px">Incorrect</span>';
              const corrOpt = escapeHtml(ev.correct_option || '—');
              const expl = escapeHtml(ev.explanation || ev.feedback || '');
              mcqBox.hidden = false;
              mcqBox.style.background = ev.is_correct ? '#ECFDF5' : '#FFFBEB';
              mcqBox.style.borderColor = ev.is_correct ? '#A7F3D0' : '#FDE68A';
              mcqBox.innerHTML = `
                <div style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;font-size:13px;color:#0F172A">
                  ${statusBadge}
                  <strong>Correct Answer: ${corrOpt}</strong>
                </div>
                ${expl ? `<div class="mcq-explanation" style="margin-top:6px;color:#334155">${expl}</div>` : ''}
              `;
            }
            wrap.querySelectorAll(`label[data-cand-choice-q="${qid}"]`).forEach(lbl => {
              const opt = lbl.dataset.candChoiceOpt;
              lbl.style.borderColor = opt === String(ev.correct_option || '').toUpperCase() ? '#10B981' : '#CBD5E1';
              lbl.style.background = opt === String(ev.correct_option || '').toUpperCase() ? '#ECFDF5' : '#FFFFFF';
            });
          } else {
            if (badge) {
              badge.textContent = `${Number(ev.score || 0).toFixed(1)}%`;
              badge.className = `badge mono ${ev.score >= 80 ? 'badge-ok' : (ev.score >= 60 ? 'badge-admin' : 'badge-warn')}`;
            }
            if (fbEl) fbEl.textContent = ev.feedback || '';
          }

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
          btn.textContent = isMcq ? 'Submit Answer' : 'Submit & Evaluate Answer';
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

  document.getElementById('candSimRole')?.addEventListener('change', (e) => {
    const customWrap = document.getElementById('interviewCustomRoleWrap');
    const customInput = document.getElementById('interview-custom-role');
    const isOther = e.target.value === 'other';
    if (customWrap) customWrap.hidden = !isOther;
    if (customInput) {
      customInput.required = isOther;
      if (!isOther) customInput.value = '';
    }
    setMsg('candSimStatus', '');
  });

  document.getElementById('candSimStartBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('candSimStartBtn');
    const selectedRole = document.getElementById('candSimRole')?.value || 'Data Scientist';
    const customInput = document.getElementById('interview-custom-role');
    let role = selectedRole;
    if (selectedRole === 'other') {
      const customRole = (customInput?.value || '').trim();
      if (!customRole) {
        setMsg('candSimStatus', 'Please specify your custom Target Role before starting.', true);
        customInput?.focus();
        return;
      }
      role = customRole;
    }
    const difficulty = document.getElementById('candSimDifficulty')?.value || 'Medium';
    const question_type = document.getElementById('candSimQuestionType')?.value || 'open_ended';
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
    const fmtLabel = questionTypeLabel(question_type);
    setMsg('candSimStatus', `Starting ${difficulty} ${role} ${fmtLabel} mock interview (${count} questions)…`);
    try {
      const session = await apiFetch('/api/interview/start-interview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          role,
          difficulty,
          count,
          question_type,
        }),
      });
      renderSession(session);
      setMsg(
        'candSimStatus',
        `Mock interview ready: ${session.job_role} (${session.difficulty}) · ${questionTypeLabel(session.question_type || question_type)} · ${(session.questions || []).length} questions.`
      );
    } catch (err) {
      setMsg('candSimStatus', err.message || 'Could not start mock interview.', true);
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById('candSimCompleteBtn')?.addEventListener('click', async () => {
    if (!activeSession) return;
    const allQuestions = Array.isArray(activeSession.questions) ? activeSession.questions : [];
    const pendingQuestions = allQuestions.filter(q => !answeredSet.has(Number(q.id)));
    if (pendingQuestions.length > 0) {
      const wrap = document.getElementById('candSimQuestionsWrap');
      const unsubmittedDrafts = [];
      pendingQuestions.forEach(q => {
        const qid = Number(q.id);
        const cardEl = document.getElementById(`candSimCard-${qid}`);
        if (cardEl) cardEl.style.borderColor = '#F59E0B';
        const isMcq = q.question_type === 'mcq';
        const hasDraft = isMcq
          ? Boolean(wrap?.querySelector(`input[name="candSimMcq-${qid}"]:checked`))
          : Boolean(document.getElementById(`candSimAns-${qid}`)?.value?.trim());
        if (hasDraft) unsubmittedDrafts.push(`Q${qid}`);
      });

      const firstCard = document.getElementById(`candSimCard-${Number(pendingQuestions[0].id)}`);
      firstCard?.scrollIntoView({ behavior: 'smooth', block: 'center' });

      const pendingLabels = pendingQuestions.map(q => `Q${q.id}`).join(', ');
      const msg = unsubmittedDrafts.length
        ? `Please click "Submit Answer" for ${unsubmittedDrafts.join(', ')} (and complete ${pendingLabels}) before finalizing—unsubmitted answers are not scored.`
        : `Please answer and click "Submit Answer" for all questions (${pendingLabels}) before viewing your final report.`;
      setMsg('candSimCompleteStatus', msg, true);
      return;
    }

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
        const fmtBadge = detectReportFormat(r);
        return `
          <div class="entry-card" style="background:#FFFFFF">
            <div class="entry-head">
              <div>
                <strong>${escapeHtml(r['Job Role'])} (${escapeHtml(r.Difficulty)})</strong>
                <div class="entry-sub">${formatDateTime(r.timestamp)}</div>
              </div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <span class="badge badge-muted">${escapeHtml(fmtBadge)}</span>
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
