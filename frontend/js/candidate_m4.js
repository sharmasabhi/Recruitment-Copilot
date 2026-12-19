/* global apiFetch, escapeHtml, formatDateTime, formatBytes, setStatus */

'use strict';

(function initCandidateMilestone4Tabs() {
  const ROLE_VOICE_PROMPTS = {
    'Data Scientist': {
      prompt: 'Walk through a machine learning or data science project you delivered, explaining how you handled Python data pipelines, feature engineering, model evaluation, and AWS or Docker deployment.',
      keywords: 'Python, SQL, Machine Learning, AWS, Docker',
    },
    'Backend Developer': {
      prompt: 'Describe how you design and scale a production Python FastAPI backend service with PostgreSQL, REST API error handling, and Docker container deployment.',
      keywords: 'Python, FastAPI, PostgreSQL, Docker, REST API',
    },
    'Cloud Engineer': {
      prompt: 'Explain how you architect fault-tolerant cloud infrastructure using AWS, Docker, Kubernetes, CI/CD automation, and monitoring.',
      keywords: 'AWS, Docker, Kubernetes, CI/CD',
    },
    'AI Engineer': {
      prompt: 'Explain how you build and evaluate an LLM or NLP retrieval pipeline using Python, LangChain, transformers, vector search, and FastAPI.',
      keywords: 'Python, Transformers, LangChain, FastAPI, NLP',
    },
  };

  let voiceRecorder = null;
  let voiceStream = null;
  let voiceChunks = [];
  let voiceSpeechRec = null;
  let voiceBlob = null;
  let voiceFilename = 'candidate_voice.wav';
  let expectedKeywords = ROLE_VOICE_PROMPTS['Backend Developer'].keywords;
  let selectedRating = 5;

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function escapeStr(str) {
    if (typeof escapeHtml === 'function') return escapeHtml(str);
    return String(str ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  // ── A. APPLICATIONS / STATUS ────────────────────────────────────────────────
  function stageBadge(stage) {
    const map = {
      Applied:           'badge-muted',
      'Resume Parsed':   'badge-admin',
      'Voice Screening': 'badge-admin',
      'AI Interview':    'badge-warn',
      'Final Decision':  'badge-ok',
    };
    return `<span class="badge ${map[stage] || 'badge-muted'}">${escapeStr(stage || 'Applied')}</span>`;
  }

  function outcomeBadge(outcome) {
    const low = String(outcome || '').toLowerCase();
    if (low.includes('selected') || low.includes('passed')) {
      return `<span class="badge badge-ok">${escapeStr(outcome)}</span>`;
    }
    if (low.includes('hold') || low.includes('reject')) {
      return `<span class="badge badge-warn">${escapeStr(outcome)}</span>`;
    }
    return `<span class="badge badge-muted">${escapeStr(outcome || 'In Review')}</span>`;
  }

  async function loadCandidateApplicationsTab() {
    const tbody = document.getElementById('candApplicationsTbody');
    if (!tbody) return;
    tbody.innerHTML = `<tr><td colspan="5"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;
    try {
      const data = await apiFetch('/api/candidate/applications');
      const rows = data.applications || [];
      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;padding:24px;color:var(--text-muted)">No applications tracked yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = rows.map(app => `
        <tr>
          <td><strong>${escapeStr(app.role_title || 'General Track')}</strong></td>
          <td><span class="badge badge-admin">${escapeStr(app.source_ats || 'Direct')}</span></td>
          <td>${stageBadge(app.current_stage)}</td>
          <td>${outcomeBadge(app.final_outcome)}</td>
          <td style="font-size:12.5px;color:var(--text-muted);white-space:nowrap">${formatDateTime(app.last_updated)}</td>
        </tr>
      `).join('');
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;padding:24px;color:var(--danger)">Failed to load applications: ${escapeStr(err.message)}</td></tr>`;
    }
  }
  document.getElementById('candAppsRefreshBtn')?.addEventListener('click', loadCandidateApplicationsTab);
  window.loadCandidateApplicationsTab = loadCandidateApplicationsTab;

  // ── B. VOICE SCREENING ──────────────────────────────────────────────────────
  function setVoiceMsg(text, isError = false) {
    const el = document.getElementById('candVoiceSubmitMsg');
    if (!el) return;
    if (typeof setStatus === 'function') {
      setStatus(el, text, isError);
    } else {
      el.textContent = text || '';
      el.className = text ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
    }
  }

  function applyVoicePromptForRole(role, serverPrompt = null, serverKeywords = null) {
    const cfg = ROLE_VOICE_PROMPTS[role] || ROLE_VOICE_PROMPTS['Backend Developer'];
    setText('candVoicePromptText', serverPrompt || cfg.prompt);
    expectedKeywords = Array.isArray(serverKeywords) && serverKeywords.length
      ? serverKeywords.join(', ')
      : cfg.keywords;
  }

  document.getElementById('candVoiceRoleSelect')?.addEventListener('change', (e) => {
    applyVoicePromptForRole(e.target.value);
  });

  function encodeWav(audioBuffer) {
    const sampleRate = audioBuffer.sampleRate || 16000;
    const ch = audioBuffer.getChannelData(0);
    const pcm = new Int16Array(ch.length);
    for (let i = 0; i < ch.length; i += 1) {
      const s = Math.max(-1, Math.min(1, ch[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const buf = new ArrayBuffer(44 + pcm.length * 2);
    const view = new DataView(buf);
    const write = (off, txt) => {
      for (let i = 0; i < txt.length; i += 1) view.setUint8(off + i, txt.charCodeAt(i));
    };
    write(0, 'RIFF');
    view.setUint32(4, 36 + pcm.length * 2, true);
    write(8, 'WAVE');
    write(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    write(36, 'data');
    view.setUint32(40, pcm.length * 2, true);
    for (let i = 0; i < pcm.length; i += 1) view.setInt16(44 + i * 2, pcm[i], true);
    return new Blob([buf], { type: 'audio/wav' });
  }

  async function toWavOrOriginal(blob) {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return { blob, name: 'candidate_voice.webm' };
      const ctx = new Ctx();
      const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
      await ctx.close();
      return { blob: encodeWav(decoded), name: 'candidate_voice.wav' };
    } catch {
      return { blob, name: 'candidate_voice.webm' };
    }
  }

  function showCandAudioPreview(blob) {
    const el = document.getElementById('candVoiceAudioPreview');
    if (!el || !blob) return;
    if (el.src && el.src.startsWith('blob:')) URL.revokeObjectURL(el.src);
    el.src = URL.createObjectURL(blob);
    el.hidden = false;
  }

  document.getElementById('candVoiceStartBtn')?.addEventListener('click', async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setVoiceMsg('Microphone recording is unavailable in this browser. Please upload a .wav or .webm audio file.', true);
      return;
    }
    try {
      voiceStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      voiceChunks = [];
      voiceRecorder = new MediaRecorder(voiceStream);
      voiceRecorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) voiceChunks.push(ev.data);
      };
      voiceRecorder.onstop = async () => {
        const raw = new Blob(voiceChunks, { type: voiceRecorder.mimeType || 'audio/webm' });
        const converted = await toWavOrOriginal(raw);
        voiceBlob = converted.blob;
        voiceFilename = converted.name;
        showCandAudioPreview(voiceBlob);
        setText('candVoiceRecStatus', `Captured ${voiceFilename} (${formatBytes(voiceBlob.size)})`);
      };
      voiceRecorder.start();

      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (SpeechRec) {
        try {
          voiceSpeechRec = new SpeechRec();
          voiceSpeechRec.continuous = true;
          voiceSpeechRec.interimResults = false;
          voiceSpeechRec.lang = 'en-US';
          voiceSpeechRec.onresult = (ev) => {
            const box = document.getElementById('candVoiceTranscriptHint');
            if (!box) return;
            const txt = Array.from(ev.results).map(r => r[0]?.transcript || '').join(' ').trim();
            if (txt) box.value = txt;
          };
          voiceSpeechRec.start();
        } catch {
          voiceSpeechRec = null;
        }
      }

      document.getElementById('candVoiceRecDot')?.classList.add('recording');
      document.getElementById('candVoiceStartBtn').disabled = true;
      document.getElementById('candVoiceStopBtn').disabled = false;
      setText('candVoiceRecStatus', 'Recording… Speak clearly for 25+ words.');
      setVoiceMsg('');
    } catch (err) {
      setVoiceMsg(`Microphone access denied: ${err.message}`, true);
    }
  });

  document.getElementById('candVoiceStopBtn')?.addEventListener('click', () => {
    try {
      if (voiceRecorder && voiceRecorder.state !== 'inactive') voiceRecorder.stop();
      if (voiceStream) {
        voiceStream.getTracks().forEach(t => t.stop());
        voiceStream = null;
      }
      if (voiceSpeechRec) {
        try { voiceSpeechRec.stop(); } catch { /* ignore */ }
        voiceSpeechRec = null;
      }
    } finally {
      document.getElementById('candVoiceRecDot')?.classList.remove('recording');
      document.getElementById('candVoiceStartBtn').disabled = false;
      document.getElementById('candVoiceStopBtn').disabled = true;
    }
  });

  document.getElementById('candVoiceFileInput')?.addEventListener('change', (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    voiceBlob = file;
    voiceFilename = file.name;
    showCandAudioPreview(file);
    setText('candVoiceRecStatus', `Selected: ${file.name} (${formatBytes(file.size)})`);
    setVoiceMsg('');
  });

  function renderCandVoiceHistory(rows) {
    const tbody = document.getElementById('candVoiceHistoryTbody');
    if (!tbody) return;
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted)">No voice screening submissions yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows.map(r => `
      <tr>
        <td><strong>${escapeStr(r.job_role || 'General')}</strong></td>
        <td><span class="badge badge-ok">Completed</span></td>
        <td class="mono">${r.word_count ?? 0}</td>
        <td class="mono"><strong>${Number(r.voice_score || 0).toFixed(1)}%</strong></td>
        <td style="font-size:12.5px;color:#475569;max-width:300px">${escapeStr((r.transcript || '').slice(0, 120))}${(r.transcript || '').length > 120 ? '…' : ''}</td>
        <td style="font-size:12px;color:var(--text-muted);white-space:nowrap">${formatDateTime(r.created_at)}</td>
      </tr>
    `).join('');
  }

  async function loadCandidateVoiceTab() {
    const pausedEl = document.getElementById('candVoicePausedNotice');
    const activeWrap = document.getElementById('candVoiceActiveWrap');
    const badgeEl = document.getElementById('candVoiceStatusBadge');
    try {
      const data = await apiFetch('/api/voice/status');
      const enabled = Boolean(data.voice_screening_enabled);
      if (pausedEl) pausedEl.hidden = enabled;
      if (activeWrap) activeWrap.hidden = !enabled;
      if (badgeEl) {
        badgeEl.textContent = enabled ? `Active (${data.speech_service_status || 'Ready'})` : 'Paused by Admin';
        badgeEl.className = `badge ${enabled ? 'badge-ok' : 'badge-warn'}`;
      }
      if (!enabled) return;

      const roleSel = document.getElementById('candVoiceRoleSelect');
      const assignedRole = data.assigned_role || 'Backend Developer';
      if (roleSel) {
        if (!Array.from(roleSel.options).some(o => o.value === assignedRole)) {
          const opt = document.createElement('option');
          opt.value = assignedRole;
          opt.textContent = assignedRole;
          roleSel.prepend(opt);
        }
        roleSel.value = assignedRole;
      }
      applyVoicePromptForRole(assignedRole, data.prompt_question, data.expected_keywords);

      const compBadge = document.getElementById('candVoiceCompletionBadge');
      if (compBadge) {
        compBadge.textContent = data.completed ? 'Completed' : 'Pending';
        compBadge.className = `badge ${data.completed ? 'badge-ok' : 'badge-warn'}`;
      }
      renderCandVoiceHistory(data.my_screenings || []);
    } catch (err) {
      setVoiceMsg(err.message || 'Unable to check voice screening availability.', true);
    }
  }

  document.getElementById('candVoiceRefreshBtn')?.addEventListener('click', loadCandidateVoiceTab);

  document.getElementById('candVoiceSubmitBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('candVoiceSubmitBtn');
    const roleVal = document.getElementById('candVoiceRoleSelect')?.value || 'Backend Developer';
    const hintVal = (document.getElementById('candVoiceTranscriptHint')?.value || '').trim();
    if (!voiceBlob && !hintVal) {
      setVoiceMsg('Please record audio, upload an audio file, or provide speech notes first.', true);
      return;
    }

    btn.disabled = true;
    setVoiceMsg('Submitting and scoring your voice response…');
    try {
      const fd = new FormData();
      if (voiceBlob) fd.append('file', voiceBlob, voiceFilename);
      fd.append('role', roleVal);
      fd.append('expected_keywords', expectedKeywords);
      if (hintVal) fd.append('transcript_hint', hintVal);

      const res = await apiFetch('/api/voice/screen', { method: 'POST', body: fd });
      const resCard = document.getElementById('candVoiceResultCard');
      if (resCard) resCard.hidden = false;
      setText('candVrStatus', 'Completed');
      setText('candVrScore', `${Number(res.voice_score || 0).toFixed(1)}%`);
      setText('candVrWords', `${res.word_count ?? 0} words`);
      setText('candVrFluency', `+${Number(res.fluency_bonus || 0).toFixed(0)} fluency bonus`);
      setText('candVrTranscript', res.transcript || '—');

      const compBadge = document.getElementById('candVoiceCompletionBadge');
      if (compBadge) {
        compBadge.textContent = 'Completed';
        compBadge.className = 'badge badge-ok';
      }
      setVoiceMsg('Voice screening completed and saved.');
      await loadCandidateVoiceTab();
    } catch (err) {
      setVoiceMsg(err.message || 'Voice screening submission failed.', true);
    } finally {
      btn.disabled = false;
    }
  });
  window.loadCandidateVoiceTab = loadCandidateVoiceTab;

  // ── C. FEEDBACK / UAT ───────────────────────────────────────────────────────
  function renderCandStars(val) {
    selectedRating = Math.max(1, Math.min(5, Number(val) || 5));
    document.querySelectorAll('#candFbStarGroup .star-btn').forEach(btn => {
      btn.classList.toggle('active', Number(btn.dataset.candStar) <= selectedRating);
    });
    setText('candFbRatingLabel', `${selectedRating} / 5 Star${selectedRating === 1 ? '' : 's'}`);
  }

  document.querySelectorAll('#candFbStarGroup .star-btn').forEach(btn => {
    btn.addEventListener('click', () => renderCandStars(Number(btn.dataset.candStar)));
  });

  function loadCandidateFeedbackTab() {
    const formCard = document.getElementById('candFeedbackFormCard');
    const thanksCard = document.getElementById('candFeedbackThanksCard');
    if (formCard) formCard.hidden = false;
    if (thanksCard) thanksCard.hidden = true;
    renderCandStars(selectedRating);
  }
  window.loadCandidateFeedbackTab = loadCandidateFeedbackTab;

  document.getElementById('candFeedbackAnotherBtn')?.addEventListener('click', () => {
    const formCard = document.getElementById('candFeedbackFormCard');
    const thanksCard = document.getElementById('candFeedbackThanksCard');
    if (formCard) formCard.hidden = false;
    if (thanksCard) thanksCard.hidden = true;
  });

  document.getElementById('candFbSubmitBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('candFbSubmitBtn');
    const msgEl = document.getElementById('candFbMsg');
    const moduleVal = document.getElementById('candFbModuleSelect')?.value || 'Overall Platform';
    const commentVal = (document.getElementById('candFbComment')?.value || '').trim();
    btn.disabled = true;
    try {
      await apiFetch('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          rating: selectedRating,
          module: moduleVal,
          comment: commentVal,
        }),
      });
      if (document.getElementById('candFbComment')) document.getElementById('candFbComment').value = '';
      const formCard = document.getElementById('candFeedbackFormCard');
      const thanksCard = document.getElementById('candFeedbackThanksCard');
      if (formCard) formCard.hidden = true;
      if (thanksCard) thanksCard.hidden = false;
      setText(
        'candFeedbackThanksText',
        `Thank you for rating ${moduleVal} (${selectedRating}/5 stars). Your feedback helps keep Recruitment Copilot above our ≥85% satisfaction standard.`
      );
      if (msgEl) { msgEl.textContent = ''; msgEl.className = 'msg'; }
    } catch (err) {
      if (msgEl) {
        msgEl.textContent = err.message || 'Could not submit feedback.';
        msgEl.className = 'msg msg-error';
      }
    } finally {
      btn.disabled = false;
    }
  });
})();
