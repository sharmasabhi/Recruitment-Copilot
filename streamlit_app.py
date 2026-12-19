"""Milestone 4 Streamlit Executive & Screening Dashboard for Recruitment Copilot."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

from dotenv import load_dotenv
import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(ROOT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")

from app.parser.extract import extract_text_from_docx, parse_text, read_resume
from feedback_service import calculate_satisfaction_summary, get_feedback_summary, save_feedback_entry
from matching.embeddings import active_embedding_backend, warmup_embedding_engine
from matching.jd_parser import parse_jd_text
from matching.evaluate import rank_candidates
from voice_screener import (
    _get_whisper_model,
    compute_final_score,
    evaluate_voice_answer,
    transcribe_audio_bytes,
)

st.set_page_config(
    page_title="Recruitment Copilot · AI Screening & Analytics",
    page_icon="🎯",
    layout="wide",
)


@st.cache_resource
def load_ai_resources() -> dict[str, str]:
    """Warm up and cache embedding + Whisper STT models once per Streamlit server lifecycle."""
    emb_backend = "fallback"
    try:
        emb_backend = warmup_embedding_engine()
    except Exception:
        emb_backend = active_embedding_backend()
    whisper_ready = _get_whisper_model() is not None
    return {
        "embedding_backend": emb_backend,
        "whisper_status": "whisper-base (loaded)" if whisper_ready else "fallback (SpeechRecognition / API)",
    }


@st.cache_data(ttl=300)
def cached_parse_jd(jd_text: str, job_role: str | None = None) -> dict:
    return parse_jd_text(jd_text, job_role=job_role or None)


def _init_session_state() -> None:
    if "intake_candidates" not in st.session_state:
        st.session_state.intake_candidates = [
            {
                "id": "demo-1",
                "full_name": "David Wilson",
                "email": "david.wilson@example.com",
                "skills": ["Python", "SQL", "AWS", "Machine Learning", "Docker", "FastAPI"],
                "experience_years": 4,
                "summary": "Data Scientist building ML pipelines with Python, SQL, AWS, and Docker.",
                "resume_score": 88.5,
                "voice_score": None,
                "final_score": None,
            },
            {
                "id": "demo-2",
                "full_name": "Maya Patel",
                "email": "maya.patel@example.com",
                "skills": ["Python", "TensorFlow", "PyTorch", "Pandas", "Kubernetes", "SQL"],
                "experience_years": 3,
                "summary": "ML Engineer specializing in TensorFlow, PyTorch, NLP, and Kubernetes.",
                "resume_score": 84.0,
                "voice_score": None,
                "final_score": None,
            },
        ]
    if "uat_ratings" not in st.session_state:
        st.session_state.uat_ratings = []


_init_session_state()
resources = load_ai_resources()

st.title("Recruitment Copilot — AI Screening, Voice & Analytics Dashboard")
st.caption(
    f"Embedding Engine: `{resources['embedding_backend']}` · Voice Engine: `{resources['whisper_status']}`"
)

tab1, tab2, tab3 = st.tabs([
    "1. Resume Screening & Intake",
    "2. Voice Screening",
    "3. Rankings, Skill-Gap, Analytics & Feedback / UAT",
])

# ── TAB 1: RESUME SCREENING & CANDIDATE INTAKE ────────────────────────────────
with tab1:
    st.subheader("Resume Screening & Candidate Intake")
    uploaded_resume = st.file_uploader(
        "Upload Candidate Resume (PDF or DOCX)",
        type=["pdf", "docx"],
        key="st_resume_uploader",
    )
    if uploaded_resume is not None:
        raw_bytes = uploaded_resume.read()
        suffix = Path(uploaded_resume.name).suffix.lower()
        text = ""
        with st.spinner("Extracting resume text and structured profile fields…"):
            try:
                if suffix == ".docx":
                    text = extract_text_from_docx(raw_bytes)
                else:
                    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                        tmp.write(raw_bytes)
                        tmp_path = tmp.name
                    try:
                        text = read_resume(tmp_path)
                    finally:
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass
                parsed = parse_text(text) if text.strip() else {}
            except Exception as exc:
                st.error(f"Could not parse resume: {exc}")
                parsed = {}

        if parsed:
            st.success(f"Parsed `{uploaded_resume.name}` successfully.")
            c1, c2, c3 = st.columns(3)
            c1.metric("Candidate Name", parsed.get("full_name") or "Unknown")
            c2.metric("Email", parsed.get("email") or "Not detected")
            c3.metric("Extracted Skills", len(parsed.get("skills") or []))

            st.write("**Skills:**", ", ".join(parsed.get("skills") or []) or "None detected")
            if st.button("Add Candidate to Evaluation Pool", type="primary"):
                cand_entry = {
                    "id": f"upload-{len(st.session_state.intake_candidates) + 1}",
                    "full_name": parsed.get("full_name") or uploaded_resume.name,
                    "email": parsed.get("email") or f"candidate{len(st.session_state.intake_candidates) + 1}@example.com",
                    "skills": parsed.get("skills") or [],
                    "summary": parsed.get("summary") or "",
                    "resume_text": text[:4000],
                    "resume_score": 75.0,
                    "voice_score": None,
                    "final_score": None,
                }
                st.session_state.intake_candidates.append(cand_entry)
                st.success(f"Added {cand_entry['full_name']} to candidate pool.")

    st.markdown("### Current Candidate Intake Pool")
    pool_df = pd.DataFrame([
        {
            "Name": c.get("full_name"),
            "Email": c.get("email"),
            "Skills": ", ".join(c.get("skills") or []),
            "Resume Score": c.get("resume_score"),
            "Voice Score": c.get("voice_score"),
            "Final Score": c.get("final_score"),
        }
        for c in st.session_state.intake_candidates
    ])
    st.dataframe(pool_df, use_container_width=True)

# ── TAB 2: VOICE SCREENING ────────────────────────────────────────────────────
with tab2:
    st.subheader("AI Voice Screening (Whisper / SpeechRecognition + Keyword & Fluency Scoring)")
    names = [c["full_name"] for c in st.session_state.intake_candidates]
    selected_name = st.selectbox("Select Candidate", names) if names else None
    target_cand = next((c for c in st.session_state.intake_candidates if c["full_name"] == selected_name), None)

    v_col1, v_col2 = st.columns(2)
    with v_col1:
        expected_kw_str = st.text_input(
            "Expected Keywords (comma-separated)",
            value="Python, SQL, Machine Learning, FastAPI, Docker",
        )
    with v_col2:
        base_resume_score = st.number_input(
            "Candidate Resume Score (0–100)",
            min_value=0.0,
            max_value=100.0,
            value=float((target_cand or {}).get("resume_score") or 80.0),
            step=1.0,
        )

    recorded_audio = st.audio_input("Record Candidate Answer via Microphone")
    uploaded_audio = st.file_uploader("Or upload WAV / WebM audio", type=["wav", "webm", "mp3", "m4a"])
    manual_transcript = st.text_area(
        "Optional Transcript / Caption Input",
        placeholder="Used if evaluating text or as fallback when offline Whisper/SpeechRecognition cannot decode audio.",
    )

    if st.button("Transcribe & Evaluate Voice Response", type="primary"):
        audio_obj = recorded_audio or uploaded_audio
        transcript_text = ""
        stt_engine = "transcript-input"
        if audio_obj is not None:
            try:
                transcript_text, stt_engine = transcribe_audio_bytes(
                    audio_obj.read(),
                    filename=getattr(audio_obj, "name", "recording.wav"),
                    transcript_hint=manual_transcript,
                )
            except ValueError as exc:
                st.error(str(exc))
        elif manual_transcript.strip():
            transcript_text = manual_transcript.strip()
        else:
            st.warning("Record audio, upload an audio file, or enter a transcript first.")

        if transcript_text:
            eval_res = evaluate_voice_answer(transcript_text, expected_kw_str)
            final_score = compute_final_score(base_resume_score, eval_res["voice_score"])
            if target_cand is not None:
                target_cand["resume_score"] = base_resume_score
                target_cand["voice_score"] = eval_res["voice_score"]
                target_cand["final_score"] = final_score

            st.info(f"**Transcription (`{stt_engine}`):** {eval_res['transcript']}")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Voice Score", f"{eval_res['voice_score']}%")
            m2.metric("Word Count", eval_res["word_count"])
            m3.metric("Fluency Bonus", f"+{int(eval_res['fluency_bonus'])}")
            m4.metric("Final Blended Score", f"{final_score}%")
            st.write("**Matched Keywords:**", ", ".join(eval_res["matched_keywords"]) or "None")
            st.write("**Missing Keywords:**", ", ".join(eval_res["missing_keywords"]) or "None")

# ── TAB 3: RANKINGS, SKILL-GAP, ANALYTICS & FEEDBACK / UAT ────────────────────
with tab3:
    st.subheader("Rankings, Skill-Gap Reports & Pipeline Analytics")
    default_jd = (
        "Job Title: Data Scientist\n"
        "Experience: 2+ years experience in Machine Learning and Python\n"
        "Education: Bachelor's degree in Computer Science\n"
        "Required Skills: Python, SQL, Machine Learning, AWS, TensorFlow, Docker"
    )
    jd_input = st.text_area("Job Description for Candidate Ranking", value=default_jd, height=130)
    if st.button("Match & Rank Candidates", type="primary"):
        parsed_job = cached_parse_jd(jd_input)
        ranked = rank_candidates(st.session_state.intake_candidates, parsed_job)[:10]
        if ranked:
            for item in ranked:
                match_cand = next((c for c in st.session_state.intake_candidates if c["id"] == item["candidate_id"]), None)
                if match_cand is not None:
                    match_cand["resume_score"] = item["matching_score"]
                    if match_cand.get("voice_score") is not None:
                        match_cand["final_score"] = compute_final_score(item["matching_score"], match_cand["voice_score"])

            rank_df = pd.DataFrame([
                {
                    "Rank": idx + 1,
                    "Candidate": r["name"],
                    "Match Score (%)": r["matching_score"],
                    "Skill Score (%)": r["skill_score"],
                    "Semantic (%)": r["semantic_score"],
                    "Matched Skills": ", ".join(r["matched_skills"]),
                    "Missing Skills": ", ".join(r["missing_skills"]),
                }
                for idx, r in enumerate(ranked)
            ])
            st.dataframe(rank_df, use_container_width=True)
            st.bar_chart(rank_df.set_index("Candidate")[["Match Score (%)", "Skill Score (%)"]])

            with st.expander("100% Candidate Skill Gap & Learning Recommendations"):
                for r in ranked:
                    st.json(r["skill_gap_report"])

    st.divider()
    st.subheader("Milestone 4 Feedback / UAT (Target ≥ 85% User Satisfaction)")
    fb_col1, fb_col2 = st.columns([1, 1])
    with fb_col1:
        rating = st.slider("Usability & Satisfaction Rating (1–5)", min_value=1, max_value=5, value=5)
        module = st.selectbox(
            "Module",
            ["Overall Platform", "Resume Screening", "AI Candidate Matching", "Voice Screening", "AI Interview & Reports"],
        )
        comment = st.text_input("Optional Comment")
        if st.button("Submit UAT Feedback"):
            try:
                res = save_feedback_entry(rating=rating, comment=comment, module=module)
                st.success(f"Feedback stored in database (Satisfaction: {res['summary']['satisfaction_pct']}%).")
            except Exception:
                st.session_state.uat_ratings.append(rating)
                st.success("Feedback recorded in session.")

    with fb_col2:
        try:
            summary = get_feedback_summary()
        except Exception:
            summary = calculate_satisfaction_summary(st.session_state.uat_ratings)
        st.metric("User Satisfaction Score", f"{summary['satisfaction_pct']}%", delta=f"Target ≥ {summary['target_pct']}%")
        st.metric("Average Rating", f"{summary['avg_rating']} / 5 ({summary['total_responses']} responses)")
