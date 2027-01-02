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
  const GENERAL_CUSTOM_ROLE_KEYWORDS = 'architecture, testing, performance, debugging, deployment, api, database, scalability';

  let voiceRecorder = null;
  let voiceStream = null;
  let voiceChunks = [];
  let voiceSpeechRec = null;
  let voiceBlob = null;
  let voiceFilename = 'candidate_voice.wav';
  let transcriptAutoCaptured = false;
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

  function setAppsMsg(text, isError = false) {
    const el = document.getElementById('candAppsMsg');
    if (!el) return;
    if (typeof setStatus === 'function') {
      setStatus(el, text, isError);
    } else {
      el.textContent = text || '';
      el.className = text ? `msg ${isError ? 'msg-error' : 'msg-ok'}` : 'msg';
    }
  }

  async function loadCandidateBenchmark(roleName) {
    const role = (roleName || '').trim();
    const barsEl = document.getElementById('bmComparisonBars');
    const chipsEl = document.getElementById('bmAnonymousScores');
    const topicsEl = document.getElementById('bmPrepTopics');
    if (!role) {
      setText('bmMyScore', '—');
      setText('bmAvgScore', '—');
      setText('bmTopScore', '—');
      setText('bmMyRank', '—');
      setText('bmPercentileSub', 'Select a role to view benchmark');
      if (barsEl) barsEl.innerHTML = '';
      if (chipsEl) chipsEl.innerHTML = '';
      if (topicsEl) topicsEl.innerHTML = '';
      return;
    }

    try {
      const bm = await apiFetch(`/api/candidate/benchmarks?role=${encodeURIComponent(role)}&t=${Date.now()}`, { cache: 'no-store' });
      const evaluated = bm.is_evaluated !== false && bm.my_rank !== null && bm.my_rank !== undefined;
      const mySc = evaluated ? Number(bm.my_score || 0) : 0;
      const avgSc = Number(bm.avg_score || 0);
      const topSc = Number(bm.top_score || 0);

      setText('bmMyScore', evaluated ? `${mySc.toFixed(1)}%` : '0.0%');
      setText('bmMyScoreSource', bm.score_source || (evaluated ? 'Latest evaluation' : 'Upload a resume to calculate your match score'));
      setText('bmAvgScore', `${avgSc.toFixed(1)}%`);
      setText('bmTopScore', `${topSc.toFixed(1)}%`);
      setText('bmMyRank', evaluated ? `#${bm.my_rank} of ${bm.total_applicants || 1}` : 'Unranked');
      setText('bmPercentileSub', evaluated ? (bm.percentile_label ? `${bm.percentile_label} of applicants` : 'Peer rank') : 'Upload a resume to rank');

      if (barsEl) {
        const rows = evaluated
          ? [
              { label: 'Your Score', val: mySc, color: '#2563EB' },
              { label: 'Role Average', val: avgSc, color: '#64748B' },
              { label: 'Top Score', val: topSc, color: '#16A34A' },
            ]
          : [
              { label: 'Role Average', val: avgSc, color: '#64748B' },
              { label: 'Top Score', val: topSc, color: '#16A34A' },
            ];
        barsEl.innerHTML = rows.map(item => `
          <div>
            <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px">
              <strong style="color:#0F172A">${escapeStr(item.label)}</strong>
              <span class="mono" style="color:#334155">${item.val.toFixed(1)}%</span>
            </div>
            <div style="height:8px;border-radius:999px;background:#E2E8F0;overflow:hidden">
              <div style="height:100%;width:${Math.min(100, Math.max(0, item.val))}%;background:${item.color};border-radius:999px"></div>
            </div>
          </div>
        `).join('');
      }

      if (chipsEl) {
        const breakdown = Array.isArray(bm.anonymous_breakdown) ? bm.anonymous_breakdown : [];
        if (breakdown.length) {
          chipsEl.innerHTML = breakdown.map(item => {
            const cls = item.is_you ? 'badge badge-admin' : 'badge badge-muted';
            return `<span class="${cls}">${escapeStr(item.label)}: ${Number(item.score || 0).toFixed(1)}%</span>`;
          }).join('');
        } else {
          chipsEl.innerHTML = (bm.anonymous_scores || []).map(txt => `<span class="badge badge-muted">${escapeStr(txt)}</span>`).join('');
        }
      }

      if (topicsEl) {
        const topics = Array.isArray(bm.top_missing_topics) ? bm.top_missing_topics : [];
        topicsEl.innerHTML = topics.length
          ? topics.map(t => `<span class="chip">${escapeStr(t)}</span>`).join('')
          : `<span class="badge badge-ok">Well aligned with top role requirements</span>`;
      }
    } catch (err) {
      if (barsEl) {
        barsEl.innerHTML = `<p class="msg msg-error" style="margin:0">${escapeStr(err.message || 'Unable to load benchmark.')}</p>`;
      }
    }
  }

  document.getElementById('candBenchmarkRoleSelect')?.addEventListener('change', (e) => {
    loadCandidateBenchmark(e.target.value);
  });

  async function loadCandidateApplicationsTab({ keepMsg = false } = {}) {
    const tbody = document.getElementById('candApplicationsTbody');
    if (!tbody) return;
    if (!keepMsg) setAppsMsg('');
    tbody.innerHTML = `<tr><td colspan="6"><div class="skeleton" style="height:28px;margin:8px 0"></div></td></tr>`;
    try {
      const data = await apiFetch(`/api/candidate/applications?t=${Date.now()}`, { cache: 'no-store' });
      const rows = data.applications || [];

      const roleSel = document.getElementById('candBenchmarkRoleSelect');
      if (roleSel) {
        const prevRole = roleSel.value;
        const uniqueRoles = Array.from(new Set(rows.map(r => r.role_title || 'General Track').filter(Boolean)));
        if (uniqueRoles.length) {
          roleSel.innerHTML = uniqueRoles.map(r => `<option value="${escapeStr(r)}">${escapeStr(r)}</option>`).join('');
          roleSel.value = uniqueRoles.includes(prevRole) ? prevRole : uniqueRoles[0];
          loadCandidateBenchmark(roleSel.value);
        } else {
          roleSel.innerHTML = '<option value="">No applied roles</option>';
          loadCandidateBenchmark('');
        }
      }

      if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted)">No applications tracked yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = rows.map(app => {
        const roleTitle = app.role_title || 'General Track';
        const appId = app.application_id || roleTitle;
        return `
          <tr>
            <td><button type="button" class="btn-secondary btn-sm" data-select-benchmark="${escapeStr(roleTitle)}" style="border:none;background:transparent;padding:0;font-weight:700;color:#0F172A;cursor:pointer;text-align:left">${escapeStr(roleTitle)}</button></td>
            <td><span class="badge badge-admin">${escapeStr(app.source_ats || 'Direct')}</span></td>
            <td>${stageBadge(app.current_stage)}</td>
            <td>${outcomeBadge(app.final_outcome)}</td>
            <td style="font-size:12.5px;color:var(--text-muted);white-space:nowrap">${formatDateTime(app.last_updated)}</td>
            <td style="text-align:right;white-space:nowrap">
              <button
                type="button"
                class="btn-danger-outline btn-sm"
                data-delete-app="${escapeStr(appId)}"
                data-delete-role="${escapeStr(roleTitle)}"
                style="border:1px solid #fecaca;color:#dc2626;background:#fff;"
              >Delete</button>
            </td>
          </tr>
        `;
      }).join('');

      tbody.querySelectorAll('button[data-select-benchmark]').forEach(btn => {
        btn.addEventListener('click', () => {
          const sel = document.getElementById('candBenchmarkRoleSelect');
          if (sel) sel.value = btn.dataset.selectBenchmark || '';
          loadCandidateBenchmark(btn.dataset.selectBenchmark || '');
        });
      });

      tbody.querySelectorAll('button[data-delete-app]').forEach(btn => {
        btn.addEventListener('click', async () => {
          const appId = btn.dataset.deleteApp || '';
          const roleLabel = btn.dataset.deleteRole || appId;
          if (!window.confirm(`Remove your application for ${roleLabel}?`)) return;

          btn.disabled = true;
          btn.textContent = 'Deleting…';
          setAppsMsg('');
          try {
            const res = await apiFetch(`/api/candidate/applications/${encodeURIComponent(appId)}`, {
              method: 'DELETE',
            });
            setAppsMsg(res.message || `Removed your application for ${roleLabel}.`);
            await loadCandidateApplicationsTab({ keepMsg: true });
          } catch (err) {
            setAppsMsg(err.message || 'Could not remove application.', true);
            btn.disabled = false;
            btn.textContent = 'Delete';
          }
        });
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--danger)">Failed to load applications: ${escapeStr(err.message)}</td></tr>`;
    }
  }
  document.getElementById('candAppsRefreshBtn')?.addEventListener('click', () => loadCandidateApplicationsTab());
  window.loadCandidateApplicationsTab = () => loadCandidateApplicationsTab();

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

  function buildCustomVoicePrompt(customRole) {
    const clean = (customRole || '').trim();
    const label = clean || '<Custom Role>';
    return `Describe your hands-on experience, key tools/technologies, and a challenging problem you solved as a ${label}.`;
  }

  function applyVoicePromptForRole(role, serverPrompt = null, serverKeywords = null) {
    const customWrap = document.getElementById('voiceCustomRoleWrap');
    const customInput = document.getElementById('voice-custom-role');
    if (role === 'other') {
      if (customWrap) customWrap.hidden = false;
      if (customInput) customInput.required = true;
      const customName = (customInput?.value || '').trim();
      setText('candVoicePromptText', serverPrompt || buildCustomVoicePrompt(customName));
      expectedKeywords = Array.isArray(serverKeywords) && serverKeywords.length
        ? serverKeywords.join(', ')
        : GENERAL_CUSTOM_ROLE_KEYWORDS;
      return;
    }

    if (customWrap) customWrap.hidden = true;
    if (customInput) {
      customInput.required = false;
      customInput.value = '';
    }
    const cfg = ROLE_VOICE_PROMPTS[role];
    if (cfg) {
      setText('candVoicePromptText', serverPrompt || cfg.prompt);
      expectedKeywords = Array.isArray(serverKeywords) && serverKeywords.length
        ? serverKeywords.join(', ')
        : cfg.keywords;
    } else {
      setText('candVoicePromptText', serverPrompt || buildCustomVoicePrompt(role));
      expectedKeywords = Array.isArray(serverKeywords) && serverKeywords.length
        ? serverKeywords.join(', ')
        : GENERAL_CUSTOM_ROLE_KEYWORDS;
    }
  }

  document.getElementById('candVoiceRoleSelect')?.addEventListener('change', (e) => {
    setVoiceMsg('');
    applyVoicePromptForRole(e.target.value);
  });

  document.getElementById('voice-custom-role')?.addEventListener('input', (e) => {
    if (document.getElementById('candVoiceRoleSelect')?.value === 'other') {
      setText('candVoicePromptText', buildCustomVoicePrompt(e.target.value));
    }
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
    const delBtn = document.getElementById('btn-delete-voice-recording');
    if (delBtn && blob) delBtn.hidden = false;
    if (!el || !blob) return;
    if (el.src && el.src.startsWith('blob:')) URL.revokeObjectURL(el.src);
    el.src = URL.createObjectURL(blob);
    el.hidden = false;
  }

  function clearCandVoiceRecording({ clearAutoTranscript = true } = {}) {
    const audioEl = document.getElementById('candVoiceAudioPreview');
    if (audioEl) {
      try { audioEl.pause(); } catch { /* ignore */ }
      if (audioEl.src && audioEl.src.startsWith('blob:')) {
        URL.revokeObjectURL(audioEl.src);
      }
      audioEl.removeAttribute('src');
      audioEl.load();
      audioEl.hidden = true;
    }

    voiceBlob = null;
    voiceChunks = [];
    voiceFilename = 'candidate_voice.wav';

    const fileInput = document.getElementById('candVoiceFileInput');
    if (fileInput) fileInput.value = '';

    const delBtn = document.getElementById('btn-delete-voice-recording');
    if (delBtn) delBtn.hidden = true;

    setText('candVoiceRecStatus', 'Ready to record');
    setVoiceMsg('');

    if (clearAutoTranscript && transcriptAutoCaptured) {
      const box = document.getElementById('candVoiceTranscriptHint');
      if (box) box.value = '';
      transcriptAutoCaptured = false;
    }
  }

  document.getElementById('btn-delete-voice-recording')?.addEventListener('click', () => {
    clearCandVoiceRecording({ clearAutoTranscript: true });
  });

  document.getElementById('candVoiceTranscriptHint')?.addEventListener('input', () => {
    transcriptAutoCaptured = false;
  });

  document.getElementById('candVoiceStartBtn')?.addEventListener('click', async () => {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setVoiceMsg('Microphone recording is unavailable in this browser. Please upload a .mp3, .wav, or .webm audio file.', true);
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
      const delBtn = document.getElementById('btn-delete-voice-recording');
      if (delBtn) delBtn.hidden = true;
      const previewEl = document.getElementById('candVoiceAudioPreview');
      if (previewEl) previewEl.hidden = true;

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
            if (txt) {
              box.value = txt;
              transcriptAutoCaptured = true;
            }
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
    const lower = (file.name || '').toLowerCase();
    const validExt = ['.mp3', '.wav', '.webm', '.m4a', '.ogg', '.flac'].some(ext => lower.endsWith(ext));
    const validMime = (file.type || '').toLowerCase().startsWith('audio/');
    if (!validExt && !validMime) {
      e.target.value = '';
      setVoiceMsg('Unsupported audio format. Please upload an .mp3, .wav, .webm, .m4a, .ogg, or .flac file.', true);
      return;
    }
    transcriptAutoCaptured = false;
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
      const customInput = document.getElementById('voice-custom-role');
      const assignedRole = data.assigned_role || 'Backend Developer';
      if (roleSel) {
        if (ROLE_VOICE_PROMPTS[assignedRole]) {
          roleSel.value = assignedRole;
          applyVoicePromptForRole(assignedRole, data.prompt_question, data.expected_keywords);
        } else {
          roleSel.value = 'other';
          if (customInput) customInput.value = assignedRole;
          applyVoicePromptForRole('other', data.prompt_question, data.expected_keywords);
        }
      } else {
        applyVoicePromptForRole(assignedRole, data.prompt_question, data.expected_keywords);
      }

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

  document.getElementById('candVoiceSubmitBtn')?.addEventListener('click', async () => {
    const btn = document.getElementById('candVoiceSubmitBtn');
    const selectedRoleOpt = document.getElementById('candVoiceRoleSelect')?.value || 'Backend Developer';
    const customInput = document.getElementById('voice-custom-role');
    let roleVal = selectedRoleOpt;
    let keywordsVal = expectedKeywords;

    if (selectedRoleOpt === 'other') {
      const customRole = (customInput?.value || '').trim();
      if (!customRole) {
        setVoiceMsg('Please enter your Target Role in "Specify Custom Role" before submitting.', true);
        customInput?.focus();
        return;
      }
      roleVal = customRole;
      keywordsVal = GENERAL_CUSTOM_ROLE_KEYWORDS;
    }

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
      fd.append('expected_keywords', keywordsVal);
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
