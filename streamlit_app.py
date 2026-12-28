"""Milestone 4 Streamlit Executive & Operations Dashboard for Recruitment Copilot."""

from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import sys
import tempfile
from typing import Any

from dotenv import load_dotenv
import pandas as pd
import plotly.express as px
import requests
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(ROOT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")

from app.auth import verify_password
from app.candidate_data import fetch_all_hydrated_candidates
from app.db import get_db_connection
from app.parser.extract import extract_text_from_docx, parse_text, read_resume
from feedback_service import calculate_satisfaction_summary, get_feedback_summary, save_feedback_entry
from interview.question_generator import generate_questions
from matching.embeddings import active_embedding_backend, warmup_embedding_engine
from matching.evaluate import compute_weighted_final_score, rank_candidates
from matching.jd_parser import parse_jd_text
from voice_screener import (
    _get_whisper_model,
    compute_final_score,
    evaluate_voice_answer,
    transcribe_audio_bytes,
)

API_BASE_URL = os.getenv("RECRUITMENT_API_URL", "http://127.0.0.1:8001").rstrip("/")
NAV_PAGES = [
    "Dashboard",
    "Resume Screening",
    "Candidate Matching",
    "Interview Assistant",
    "Voice Screening",
    "Analytics",
    "Reports",
]

st.set_page_config(
    page_title="Recruitment Copilot · Executive & Operations Dashboard",
    page_icon="🎯",
    layout="wide",
)


@st.cache_resource
def load_ai_resources() -> dict[str, str]:
    """Warm up and cache embedding + Whisper STT engines once per Streamlit lifecycle."""
    try:
        emb_backend = warmup_embedding_engine()
    except Exception:
        emb_backend = active_embedding_backend()
    whisper_ready = _get_whisper_model() is not None
    return {
        "embedding_backend": emb_backend,
        "whisper_status": "whisper-base (loaded)" if whisper_ready else "fallback (SpeechRecognition / Web Speech)",
    }


@st.cache_data(ttl=300)
def cached_parse_jd(jd_text: str, job_role: str | None = None) -> dict[str, Any]:
    return parse_jd_text(jd_text, job_role=job_role or None)


def _init_session_state() -> None:
    defaults: dict[str, Any] = {
        "logged_in": False,
        "auth_token": "",
        "auth_user": {},
        "auth_source": "",
        "session_candidates": [],
        "uat_ratings": [],
        "latest_ranked_df": None,
        "latest_ranked_raw": [],
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _read_standalone_credentials() -> tuple[str, str]:
    env_email = os.getenv("STREAMLIT_DEMO_EMAIL", "").strip()
    env_pass = os.getenv("STREAMLIT_DEMO_PASSWORD", "").strip()
    if env_email and env_pass:
        return env_email, env_pass
    try:
        sec_email = str(st.secrets.get("auth_email", "")).strip()
        sec_pass = str(st.secrets.get("auth_password", "")).strip()
        if sec_email and sec_pass:
            return sec_email, sec_pass
    except Exception:
        pass
    return "", ""


def _authenticate_recruiter(email: str, password: str) -> tuple[bool, dict[str, Any] | None, str]:
    """Authenticate via FastAPI /api/auth/login first, falling back to DB or env/secrets."""
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        return False, None, "Please enter both email and password."

    try:
        resp = requests.post(
            f"{API_BASE_URL}/api/auth/login",
            json={"email": clean_email, "password": password},
            timeout=5,
        )
        if resp.status_code == 200:
            payload = resp.json()
            user = payload.get("user") or {}
            role = str(user.get("role") or "").lower()
            if role not in {"hr_manager", "admin"}:
                return False, None, "Access restricted to Recruiter / HR Manager / Admin accounts."
            return True, {"user": user, "token": payload.get("access_token", ""), "source": "api"}, ""
        detail = ""
        try:
            detail = resp.json().get("detail", "")
        except Exception:
            detail = resp.text
        return False, None, detail or f"Login failed ({resp.status_code})."
    except requests.RequestException:
        pass

    # Standalone database fallback if FastAPI is offline
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id::text AS id, full_name, email, role, password_hash, is_active
                    FROM public.users
                    WHERE LOWER(email) = %s
                    LIMIT 1
                    """,
                    (clean_email,),
                )
                row = cur.fetchone()
        if row and row.get("is_active", True) and verify_password(password, row.get("password_hash") or ""):
            if str(row.get("role") or "").lower() not in {"hr_manager", "admin"}:
                return False, None, "Access restricted to Recruiter / HR Manager / Admin accounts."
            user_obj = {
                "id": row["id"],
                "full_name": row.get("full_name") or row["email"],
                "email": row["email"],
                "role": row["role"],
            }
            return True, {"user": user_obj, "token": "", "source": "db"}, ""
        if row:
            return False, None, "Invalid email or password."
    except Exception:
        pass

    # Standalone env / st.secrets fallback when neither API nor DB is available
    cfg_email, cfg_pass = _read_standalone_credentials()
    if cfg_email and cfg_pass and clean_email == cfg_email.lower() and password == cfg_pass:
        return True, {
            "user": {"id": "standalone-admin", "full_name": "Recruiter Admin", "email": cfg_email, "role": "hr_manager"},
            "token": "",
            "source": "env",
        }, ""

    return False, None, "Unable to verify credentials (backend offline and no matching standalone credentials)."


def _api_get(path: str, token: str) -> dict[str, Any] | list[Any] | None:
    if not token:
        return None
    try:
        resp = requests.get(
            f"{API_BASE_URL}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=6,
        )
        if resp.status_code == 200:
            return resp.json()
    except requests.RequestException:
        return None
    return None


def _offline_fallback_snapshot() -> dict[str, Any]:
    candidates = [
        {
            "id": "demo-1",
            "full_name": "David Wilson",
            "email": "david.wilson@example.com",
            "role": "Data Scientist",
            "source": "LinkedIn",
            "skills": ["Python", "SQL", "AWS", "Machine Learning", "Docker", "FastAPI"],
            "experience_years": 5,
            "education": [{"degree": "M.S. Data Science", "institution": "State University"}],
            "summary": "Data Scientist building production ML pipelines with Python, SQL, AWS, and Docker.",
            "resume_status": "parsed",
            "resume_score": 88.5,
            "voice_score": 86.0,
            "interview_score": 89.0,
            "stage": "Selected",
        },
        {
            "id": "demo-2",
            "full_name": "Maya Patel",
            "email": "maya.patel@example.com",
            "role": "AI Engineer",
            "source": "Company Portal",
            "skills": ["Python", "TensorFlow", "PyTorch", "Pandas", "Kubernetes", "NLP"],
            "experience_years": 4,
            "education": [{"degree": "B.Tech Computer Science", "institution": "Tech Institute"}],
            "summary": "AI Engineer specializing in LLM orchestration, TensorFlow, PyTorch, and Kubernetes.",
            "resume_status": "parsed",
            "resume_score": 84.0,
            "voice_score": 82.0,
            "interview_score": 85.0,
            "stage": "Interviewed",
        },
        {
            "id": "demo-3",
            "full_name": "Arjun Mehta",
            "email": "arjun.mehta@example.com",
            "role": "Backend Developer",
            "source": "Naukri",
            "skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "Redis"],
            "experience_years": 3,
            "education": [{"degree": "B.S. Software Engineering", "institution": "Metro College"}],
            "summary": "Backend engineer focused on FastAPI microservices and PostgreSQL optimization.",
            "resume_status": "parsed",
            "resume_score": 76.0,
            "voice_score": 78.0,
            "interview_score": 74.0,
            "stage": "Shortlisted",
        },
        {
            "id": "demo-4",
            "full_name": "Elena Rostova",
            "email": "elena.rostova@example.com",
            "role": "Cloud Engineer",
            "source": "Referral",
            "skills": ["AWS", "Terraform", "Docker", "Linux"],
            "experience_years": 2,
            "education": [{"degree": "B.S. Information Systems", "institution": "City University"}],
            "summary": "Cloud infrastructure engineer automating AWS deployments and CI/CD pipelines.",
            "resume_status": "parsed",
            "resume_score": 61.0,
            "voice_score": None,
            "interview_score": 54.0,
            "stage": "Rejected",
        },
    ]
    resumes = [
        {
            "candidate_name": c["full_name"],
            "candidate_email": c["email"],
            "file_name": f"{c['full_name'].replace(' ', '_')}_Resume.pdf",
            "extracted_skills": c["skills"],
            "upload_status": c["resume_status"],
            "created_at": "2026-12-20T10:00:00Z",
        }
        for c in candidates
    ]
    interviews = [
        {
            "Candidate": c["full_name"],
            "candidate_email": c["email"],
            "Job Role": c["role"],
            "Difficulty": "Medium",
            "Overall Score": c["interview_score"],
            "technical_score": c["interview_score"],
            "clarity_score": 82.0,
            "completeness_score": 80.0,
            "Recommendation": "Strong Hire" if c["interview_score"] >= 85 else ("Hire" if c["interview_score"] >= 70 else "Hold"),
            "matched_concepts": c["skills"][:3],
            "missing_concepts": ["Kubernetes", "System Design"] if c["interview_score"] < 80 else [],
            "ats_provider": c["source"],
            "ats_status": "Selected / Interview Passed - Next Round" if c["interview_score"] >= 70 else "Hold / Rejected - Skill Review",
            "timestamp": "2026-12-21T14:30:00Z",
        }
        for c in candidates
    ]
    voice_rows = [
        {
            "candidate_name": c["full_name"],
            "candidate_email": c["email"],
            "job_role": c["role"],
            "word_count": 48,
            "voice_score": c["voice_score"],
            "resume_score": c["resume_score"],
            "final_score": compute_final_score(c["resume_score"], c["voice_score"]),
            "matched_keywords": c["skills"][:3],
            "created_at": "2026-12-21T11:00:00Z",
        }
        for c in candidates
        if c["voice_score"] is not None
    ]
    return {
        "mode": "Offline Demo Fallback",
        "candidates": candidates,
        "resumes": resumes,
        "interviews": interviews,
        "voice_screenings": voice_rows,
        "analytics": {},
    }


def _load_db_snapshot() -> dict[str, Any] | None:
    try:
        hydrated = fetch_all_hydrated_candidates()
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT r.file_name, r.upload_status, r.extracted_skills, r.created_at,
                           u.full_name AS candidate_name, u.email AS candidate_email
                    FROM public.resumes r
                    JOIN public.users u ON u.id = r.candidate_id
                    ORDER BY r.created_at DESC
                    LIMIT 100
                    """
                )
                resumes = cur.fetchall()

                cur.execute(
                    """
                    SELECT id::text AS report_id, candidate_id::text AS candidate_id,
                           candidate_name AS "Candidate", candidate_email,
                           job_role AS "Job Role", difficulty AS "Difficulty",
                           overall_score::float AS "Overall Score",
                           technical_score::float AS technical_score,
                           clarity_score::float AS clarity_score,
                           completeness_score::float AS completeness_score,
                           recommendation AS "Recommendation",
                           matched_concepts, missing_concepts,
                           COALESCE(NULLIF(ats_provider, ''), 'Company Portal') AS ats_provider,
                           ats_status, created_at::text AS timestamp
                    FROM public.interview_reports
                    ORDER BY overall_score DESC, created_at DESC
                    LIMIT 100
                    """
                )
                interviews = cur.fetchall()

                cur.execute(
                    """
                    SELECT candidate_name, candidate_email, job_role, word_count,
                           voice_score::float AS voice_score,
                           resume_score::float AS resume_score,
                           final_score::float AS final_score,
                           matched_keywords, missing_keywords, transcript, created_at::text AS created_at
                    FROM public.voice_screenings
                    ORDER BY created_at DESC
                    LIMIT 100
                    """
                )
                voice_rows = cur.fetchall()

                cur.execute(
                    """
                    SELECT DISTINCT LOWER(candidate_email) AS email, provider
                    FROM public.ats_sync_logs
                    WHERE action = 'Candidate Sync' AND COALESCE(candidate_email, '') <> ''
                    """
                )
                ats_sources = {r["email"]: str(r["provider"] or "ATS").title() for r in cur.fetchall()}
    except Exception:
        return None

    return _merge_snapshot(
        mode="Direct PostgreSQL",
        hydrated=hydrated,
        resumes=resumes,
        interviews=interviews,
        voice_rows=voice_rows,
        ats_sources=ats_sources,
        analytics={},
    )


def _merge_snapshot(
    *,
    mode: str,
    hydrated: list[dict[str, Any]],
    resumes: list[dict[str, Any]],
    interviews: list[dict[str, Any]],
    voice_rows: list[dict[str, Any]],
    ats_sources: dict[str, str],
    analytics: dict[str, Any],
) -> dict[str, Any]:
    int_by_email: dict[str, dict[str, Any]] = {}
    for rep in interviews:
        em = str(rep.get("candidate_email") or "").strip().lower()
        if em and em not in int_by_email:
            int_by_email[em] = rep

    voice_by_email: dict[str, dict[str, Any]] = {}
    for vr in voice_rows:
        em = str(vr.get("candidate_email") or "").strip().lower()
        if em and em not in voice_by_email:
            voice_by_email[em] = vr

    merged_candidates: list[dict[str, Any]] = []
    for c in hydrated:
        em = str(c.get("email") or "").strip().lower()
        rep = int_by_email.get(em)
        vr = voice_by_email.get(em)
        role = (rep or {}).get("Job Role") or (vr or {}).get("job_role") or "General Candidate"
        source = ats_sources.get(em) or ((rep or {}).get("ats_provider") or "").title() or "Company Portal"
        int_score = float(rep["Overall Score"]) if rep and rep.get("Overall Score") is not None else 0.0
        rec = str((rep or {}).get("Recommendation") or "")
        if rec in {"Strong Hire", "Hire"} or int_score >= 70:
            stage = "Selected"
        elif rep is not None and int_score < 60:
            stage = "Rejected"
        elif rep is not None:
            stage = "Interviewed"
        elif vr is not None or c.get("resume_status") == "parsed":
            stage = "Shortlisted"
        else:
            stage = "Applied"

        merged_candidates.append({
            **c,
            "role": role,
            "source": source,
            "interview_score": int_score if rep else None,
            "voice_score": float(vr["voice_score"]) if vr and vr.get("voice_score") is not None else c.get("voice_score"),
            "resume_score": float(c.get("profile_completion") or 0) or (75.0 if c.get("resume_status") == "parsed" else 40.0),
            "stage": stage,
        })

    for extra in st.session_state.get("session_candidates", []):
        merged_candidates.append(extra)

    return {
        "mode": mode,
        "candidates": merged_candidates,
        "resumes": resumes,
        "interviews": interviews,
        "voice_screenings": voice_rows,
        "analytics": analytics,
    }


def _load_platform_snapshot() -> dict[str, Any]:
    token = st.session_state.get("auth_token", "")
    if token:
        cand_res = _api_get("/api/admin/candidates", token)
        res_res = _api_get("/api/admin/resumes", token)
        int_res = _api_get("/api/interview/reports", token)
        voice_res = _api_get("/api/voice/screenings", token)
        an_res = _api_get("/api/admin/analytics", token)

        if isinstance(cand_res, dict) and isinstance(cand_res.get("candidates"), list):
            # Enrich with hydrated skills/education/experience when available locally
            hydrated = cand_res["candidates"]
            try:
                hydrated_full = fetch_all_hydrated_candidates()
                by_id = {x["id"]: x for x in hydrated_full}
                hydrated = [{**row, **by_id.get(row["id"], {})} for row in hydrated]
            except Exception:
                pass
            return _merge_snapshot(
                mode="Live FastAPI + PostgreSQL",
                hydrated=hydrated,
                resumes=res_res if isinstance(res_res, list) else (res_res or {}).get("resumes", []),
                interviews=(int_res or {}).get("reports", []) if isinstance(int_res, dict) else [],
                voice_rows=(voice_res or {}).get("screenings", []) if isinstance(voice_res, dict) else [],
                ats_sources={},
                analytics=an_res if isinstance(an_res, dict) else {},
            )

    db_snap = _load_db_snapshot()
    if db_snap is not None:
        return db_snap
    snap = _offline_fallback_snapshot()
    snap["candidates"] = snap["candidates"] + list(st.session_state.get("session_candidates", []))
    return snap


def compute_final_candidate_score(
    skill_score: float,
    experience_score: float,
    education_score: float,
    interview_score: float,
) -> float:
    """Module 2 weighted formula: 0.40*Skill + 0.30*Experience + 0.20*Education + 0.10*Interview."""
    return compute_weighted_final_score(skill_score, experience_score, education_score, interview_score)


def _build_ranked_dataframe(candidates: list[dict[str, Any]], jd_text: str) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    parsed_job = cached_parse_jd(jd_text)
    if not candidates:
        return pd.DataFrame(), []
    ranked_raw = rank_candidates(candidates, parsed_job, sort_by_final_score=True)
    by_id = {str(c.get("id")): c for c in candidates}

    rows: list[dict[str, Any]] = []
    for item in ranked_raw:
        cid = str(item.get("candidate_id"))
        src_cand = by_id.get(cid, {})
        skill_sc = float(item.get("skill_score") or 0.0)
        exp_sc = float(item.get("experience_score") or 0.0)
        edu_sc = float(item.get("education_score") or 0.0)
        int_sc = float(src_cand.get("interview_score") or 0.0)
        final_sc = compute_final_candidate_score(skill_sc, exp_sc, edu_sc, int_sc)
        rows.append({
            "Candidate": item.get("name") or src_cand.get("full_name") or "Candidate",
            "Email": src_cand.get("email") or "",
            "Target Role": parsed_job.get("job_role") or src_cand.get("role") or "Target Role",
            "SkillScore": round(skill_sc, 1),
            "ExperienceScore": round(exp_sc, 1),
            "EducationScore": round(edu_sc, 1),
            "InterviewScore": round(int_sc, 1),
            "FinalScore": final_sc,
            "SemanticScore": round(float(item.get("semantic_score") or 0.0), 1),
            "Stage": src_cand.get("stage") or "Applied",
            "Matched Skills": ", ".join(item.get("matched_skills") or []),
            "Missing Skills": ", ".join(item.get("missing_skills") or []),
        })

    df = pd.DataFrame(rows).sort_values(by="FinalScore", ascending=False, kind="mergesort").reset_index(drop=True)
    df.insert(0, "Rank", range(1, len(df) + 1))
    return df, ranked_raw


def _render_login_gate() -> None:
    st.title("Recruitment Copilot — Recruiter & Admin Login")
    st.caption("Sign in with an authenticated HR Manager or Admin account to access the executive dashboard.")

    col_left, _ = st.columns([1.15, 1.85])
    with col_left:
        with st.form("rc_login_form", clear_on_submit=False):
            email_in = st.text_input("Work Email", placeholder="hr@resume.com")
            pass_in = st.text_input("Password", type="password", placeholder="Enter your password")
            submitted = st.form_submit_button("Sign In", type="primary")
            if submitted:
                ok, sess, err_msg = _authenticate_recruiter(email_in, pass_in)
                if ok and sess:
                    st.session_state.logged_in = True
                    st.session_state.auth_token = sess["token"]
                    st.session_state.auth_user = sess["user"]
                    st.session_state.auth_source = sess["source"]
                    st.rerun()
                else:
                    st.error(err_msg)


def _render_dashboard_page(snapshot: dict[str, Any]) -> None:
    st.subheader("Executive Recruitment Overview")
    candidates = snapshot["candidates"]
    interviews = snapshot["interviews"]
    resumes = snapshot["resumes"]

    total_apps = len(candidates)
    shortlisted = sum(1 for c in candidates if c.get("stage") in {"Shortlisted", "Interviewed", "Selected"})
    rejected = sum(1 for c in candidates if c.get("stage") == "Rejected")
    active_roles = len({str(c.get("role") or "").strip() for c in candidates if c.get("role")}) or 4

    ranked_df = st.session_state.get("latest_ranked_df")
    if ranked_df is not None and not ranked_df.empty:
        match_accuracy = float(ranked_df["FinalScore"].mean())
    else:
        parsed_cnt = sum(1 for r in resumes if r.get("upload_status") == "parsed")
        match_accuracy = round((parsed_cnt / max(len(resumes), 1)) * 100.0, 1) if resumes else 85.0

    selected_cnt = sum(
        1 for rep in interviews
        if float(rep.get("Overall Score") or 0) >= 70 or rep.get("Recommendation") in {"Strong Hire", "Hire"}
    )
    hiring_success_rate = round((selected_cnt / len(interviews)) * 100.0, 1) if interviews else (
        round((shortlisted / max(total_apps, 1)) * 100.0, 1)
    )

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Total Applications", total_apps)
    c2.metric("Shortlisted Candidates", shortlisted)
    c3.metric("Rejected Candidates", rejected)
    c4.metric("Active Job Openings", active_roles)
    c5.metric("Match Accuracy", f"{match_accuracy:.1f}%")
    c6.metric("Hiring Success Rate", f"{hiring_success_rate:.1f}%")

    st.divider()
    search_query = st.text_input("Search Candidate", placeholder="Filter by candidate name, role, email, or skill…")

    cand_df = pd.DataFrame([
        {
            "Name": c.get("full_name") or "—",
            "Email": c.get("email") or "—",
            "Role": c.get("role") or "General",
            "Source": c.get("source") or "Company Portal",
            "Stage": c.get("stage") or "Applied",
            "Skills": ", ".join(c.get("skills") or []),
            "Experience (yrs)": c.get("experience_years") or 0,
            "Interview Score (%)": round(float(c["interview_score"]), 1) if c.get("interview_score") is not None else None,
        }
        for c in candidates
    ])

    if search_query.strip() and not cand_df.empty:
        q = search_query.strip().lower()
        mask = (
            cand_df["Name"].astype(str).str.lower().str.contains(q, na=False)
            | cand_df["Role"].astype(str).str.lower().str.contains(q, na=False)
            | cand_df["Email"].astype(str).str.lower().str.contains(q, na=False)
            | cand_df["Skills"].astype(str).str.lower().str.contains(q, na=False)
        )
        cand_df = cand_df[mask]

    st.dataframe(cand_df, width="stretch", hide_index=True)


def _render_resume_screening_page(snapshot: dict[str, Any]) -> None:
    st.subheader("Resume Screening & Parsing")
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

            if st.button("Add Parsed Candidate to Session Pool", type="primary"):
                cand_entry = {
                    "id": f"session-{len(st.session_state.session_candidates) + 1}",
                    "full_name": parsed.get("full_name") or uploaded_resume.name,
                    "email": parsed.get("email") or f"candidate{len(st.session_state.session_candidates) + 1}@example.com",
                    "role": "Data Scientist",
                    "source": "Company Portal",
                    "stage": "Shortlisted",
                    "skills": parsed.get("skills") or [],
                    "experience_years": parsed.get("experience_years") or 2,
                    "education": parsed.get("education") or [],
                    "summary": parsed.get("summary") or "",
                    "resume_text": text[:4000],
                    "resume_score": 78.0,
                    "voice_score": None,
                    "interview_score": None,
                }
                st.session_state.session_candidates.append(cand_entry)
                st.success(f"Added {cand_entry['full_name']} to evaluation pool.")

    st.markdown("### Parsed Resume Records")
    res_df = pd.DataFrame([
        {
            "Candidate": r.get("candidate_name") or "—",
            "Email": r.get("candidate_email") or "—",
            "File Name": r.get("file_name") or "—",
            "Extracted Skills": ", ".join(r.get("extracted_skills") or []),
            "Status": r.get("upload_status") or "parsed",
            "Uploaded": str(r.get("created_at") or "")[:19],
        }
        for r in snapshot["resumes"]
    ])
    st.dataframe(res_df, width="stretch", hide_index=True)


def _render_candidate_matching_page(snapshot: dict[str, Any]) -> None:
    st.subheader("Weighted Candidate Matching & Ranking (Module 2)")
    st.caption(
        "`FinalScore = 0.40 * SkillScore + 0.30 * ExperienceScore + 0.20 * EducationScore + 0.10 * InterviewScore`"
    )

    default_jd = (
        "Job Title: Data Scientist\n"
        "Experience: 2+ years experience in Machine Learning and Python\n"
        "Education: Bachelor's degree in Computer Science\n"
        "Required Skills: Python, SQL, Machine Learning, AWS, TensorFlow, Docker"
    )
    jd_input = st.text_area("Job Description", value=default_jd, height=130)

    if st.button("Compute Weighted Rankings", type="primary") or st.session_state.get("latest_ranked_df") is None:
        rank_df, ranked_raw = _build_ranked_dataframe(snapshot["candidates"], jd_input)
        st.session_state.latest_ranked_df = rank_df
        st.session_state.latest_ranked_raw = ranked_raw

    rank_df = st.session_state.get("latest_ranked_df")
    ranked_raw = st.session_state.get("latest_ranked_raw") or []
    if rank_df is not None and not rank_df.empty:
        st.dataframe(rank_df, width="stretch", hide_index=True)
        with st.expander("100% Candidate Skill Gap & Learning Recommendations"):
            for item in ranked_raw[:10]:
                st.markdown(f"**{item['name']}** — Match `{item['matching_score']}%`")
                st.json(item["skill_gap_report"])
    else:
        st.info("No candidate profiles available to rank.")


def _render_interview_assistant_page(snapshot: dict[str, Any]) -> None:
    st.subheader("AI Interview Assistant & Evaluation Reports")
    col_a, col_b, col_c, col_d = st.columns(4)
    role_in = col_a.selectbox(
        "Target Role",
        ["Data Scientist", "Backend Developer", "Cloud Engineer", "AI Engineer", "Business Analyst", "DevOps Engineer"],
    )
    diff_in = col_b.selectbox("Difficulty", ["Easy", "Medium", "Hard"], index=1)
    qtype_in = col_c.selectbox("Question Format", ["open_ended", "mcq", "mixed"])
    qcount_in = col_d.slider("Question Count", min_value=1, max_value=10, value=5)

    if st.button("Preview Role Interview Questions", type="primary"):
        gen = generate_questions(role=role_in, difficulty=diff_in, count=qcount_in, question_type=qtype_in)
        for q in gen.get("questions", []):
            with st.expander(f"Q{q['id']}. {q['question']} ({q.get('question_type', 'open_ended').upper()})"):
                if q.get("options"):
                    for k, v in q["options"].items():
                        st.write(f"**{k}.** {v}")
                    st.success(f"Correct Answer: {q.get('correct_option')} — {q.get('explanation', '')}")
                else:
                    st.write("**Expected Concepts:**", ", ".join(q.get("expected_concepts") or []))

    st.markdown("### Completed Interview Reports")
    rep_df = pd.DataFrame([
        {
            "Candidate": r.get("Candidate") or "—",
            "Email": r.get("candidate_email") or "—",
            "Role": r.get("Job Role") or "—",
            "Difficulty": r.get("Difficulty") or "Medium",
            "Interview Score (%)": r.get("Overall Score") or 0.0,
            "Technical (%)": r.get("technical_score") or 0.0,
            "Clarity (%)": r.get("clarity_score") or 0.0,
            "Completeness (%)": r.get("completeness_score") or 0.0,
            "Recommendation": r.get("Recommendation") or "Hold",
            "ATS Status": r.get("ats_status") or "—",
        }
        for r in snapshot["interviews"]
    ])
    st.dataframe(rep_df, width="stretch", hide_index=True)


def _render_voice_screening_page(snapshot: dict[str, Any]) -> None:
    st.subheader("AI Voice Screening (Audio Input, SpeechRecognition Fallback & Fluency Scoring)")
    with st.expander("Voice Screening Architecture & Tech-Stack Mapping", expanded=True):
        st.markdown(
            "**Pipeline Flow:** `Candidate` → `Speech Input` → `Speech-to-Text` → "
            "`LLM Evaluation` → `Score Generation` → `Feedback`"
        )
        t1, t2, t3, t4, t5 = st.columns(5)
        t1.markdown("**Speech Input**\n\nMicrophone (`st.audio_input` / Audio Upload)")
        t2.markdown("**Speech-to-Text**\n\nWhisper & `SpeechRecognition` fallback")
        t3.markdown("**Evaluation**\n\nGPT / LLM & Keyword Fluency Rubric")
        t4.markdown("**Frontend UI**\n\nStreamlit & Web Portals")
        t5.markdown("**Data Layer**\n\nPostgreSQL (Supabase) · MongoDB/MySQL spec")

    names = [c.get("full_name") or c.get("email") for c in snapshot["candidates"]]
    selected_name = st.selectbox("Select Candidate", names) if names else None
    target_cand = next((c for c in snapshot["candidates"] if (c.get("full_name") or c.get("email")) == selected_name), None)

    v1, v2 = st.columns(2)
    expected_kw_str = v1.text_input(
        "Expected Keywords (comma-separated)",
        value="Python, SQL, Machine Learning, FastAPI, Docker",
    )
    base_resume_score = v2.number_input(
        "Base Resume Score (0–100)",
        min_value=0.0,
        max_value=100.0,
        value=float((target_cand or {}).get("resume_score") or 80.0),
        step=1.0,
    )

    recorded_audio = st.audio_input("Record Candidate Answer via Microphone")
    uploaded_audio = st.file_uploader("Or upload MP3 / WAV / WebM audio", type=["mp3", "wav", "webm", "m4a"])
    manual_transcript = st.text_area(
        "Web Speech / Transcript Fallback",
        placeholder="Paste speech transcript or notes if evaluating without live audio STT…",
    )

    if st.button("Transcribe & Evaluate Voice Screening", type="primary"):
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
            blended = compute_final_score(base_resume_score, eval_res["voice_score"])
            st.info(f"**Transcription (`{stt_engine}`):** {eval_res['transcript']}")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Voice Score", f"{eval_res['voice_score']}%")
            m2.metric("Word Count", eval_res["word_count"])
            m3.metric("Fluency Bonus", f"+{int(eval_res['fluency_bonus'])}")
            m4.metric("Final Blended Score", f"{blended}%")
            st.write("**Matched Keywords:**", ", ".join(eval_res["matched_keywords"]) or "None")
            st.write("**Missing Keywords:**", ", ".join(eval_res["missing_keywords"]) or "None")

    st.markdown("### Saved Voice Screening Submissions")
    vs_df = pd.DataFrame([
        {
            "Candidate": v.get("candidate_name") or "—",
            "Role": v.get("job_role") or "—",
            "Words": v.get("word_count") or 0,
            "Voice Score (%)": v.get("voice_score") or 0.0,
            "Final Score (%)": v.get("final_score") or 0.0,
            "Matched Keywords": ", ".join(v.get("matched_keywords") or []),
            "Submitted": str(v.get("created_at") or "")[:19],
        }
        for v in snapshot["voice_screenings"]
    ])
    st.dataframe(vs_df, width="stretch", hide_index=True)


def _render_analytics_page(snapshot: dict[str, Any]) -> None:
    st.subheader("Visual Recruitment Analytics (Module 3)")
    candidates = snapshot["candidates"]
    interviews = snapshot["interviews"]

    applied_cnt = len(candidates)
    shortlisted_cnt = sum(1 for c in candidates if c.get("stage") in {"Shortlisted", "Interviewed", "Selected"})
    interviewed_cnt = max(
        len({str(r.get("candidate_email") or r.get("Candidate") or "").lower() for r in interviews}),
        sum(1 for c in candidates if c.get("stage") in {"Interviewed", "Selected"}),
    )
    selected_cnt = sum(1 for c in candidates if c.get("stage") == "Selected")

    funnel_df = pd.DataFrame({
        "Stage": ["Applied", "Shortlisted", "Interviewed", "Selected"],
        "Candidates": [applied_cnt, shortlisted_cnt, interviewed_cnt, selected_cnt],
    })

    source_aliases = {
        "linkedin": "LinkedIn",
        "naukri": "Naukri",
        "referral": "Referral",
        "direct": "Company Portal",
        "portal": "Company Portal",
        "company portal": "Company Portal",
    }
    src_counts: Counter[str] = Counter()
    for c in candidates:
        raw_src = str(c.get("source") or "Company Portal").strip()
        norm_src = source_aliases.get(raw_src.lower(), raw_src or "Company Portal")
        src_counts[norm_src] += 1
    if not candidates:
        src_counts.update({"Company Portal": 3, "LinkedIn": 4, "Naukri": 2, "Referral": 2})
    else:
        for canonical_src in ("LinkedIn", "Naukri", "Referral", "Company Portal"):
            src_counts.setdefault(canonical_src, 0)
    source_df = pd.DataFrame({
        "Source": list(src_counts.keys()),
        "Candidates": list(src_counts.values()),
    })

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Hiring Funnel**")
        fig_funnel = px.funnel(funnel_df, x="Candidates", y="Stage", color="Stage")
        fig_funnel.update_layout(showlegend=False, margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_funnel, width="stretch")

    with col2:
        st.markdown("**Candidate Sources Breakdown**")
        fig_pie = px.pie(source_df, values="Candidates", names="Source", hole=0.35)
        fig_pie.update_layout(margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_pie, width="stretch")

    st.markdown("**Skills Demand & Gap Analysis**")
    skill_counts: Counter[str] = Counter()
    missing_counts: Counter[str] = Counter()
    for c in candidates:
        for sk in (c.get("skills") or []):
            skill_counts[str(sk).strip()] += 1
    for rep in interviews:
        for mk in (rep.get("missing_concepts") or []):
            missing_counts[str(mk).strip()] += 1

    all_skill_keys = list(dict.fromkeys(list(skill_counts.keys())[:10] + list(missing_counts.keys())[:10]))[:12]
    if not all_skill_keys:
        all_skill_keys = ["Python", "SQL", "Machine Learning", "AWS", "Docker", "FastAPI"]
        skill_counts = Counter({"Python": 8, "SQL": 7, "Machine Learning": 6, "AWS": 5, "Docker": 5, "FastAPI": 4})
        missing_counts = Counter({"AWS": 3, "Docker": 2, "Kubernetes": 4})

    skills_df = pd.DataFrame({
        "Skill": all_skill_keys,
        "Candidate Supply": [skill_counts.get(k, 0) for k in all_skill_keys],
        "Skill Gaps": [missing_counts.get(k, 0) for k in all_skill_keys],
    }).set_index("Skill")
    st.bar_chart(skills_df)


def _render_reports_page(snapshot: dict[str, Any]) -> None:
    st.subheader("Executive Reports & UAT Satisfaction")
    ranked_df = st.session_state.get("latest_ranked_df")
    if ranked_df is None or ranked_df.empty:
        default_jd = "Job Title: Data Scientist\nRequired Skills: Python, SQL, Machine Learning, AWS, Docker"
        ranked_df, _ = _build_ranked_dataframe(snapshot["candidates"], default_jd)
        st.session_state.latest_ranked_df = ranked_df

    st.dataframe(ranked_df, width="stretch", hide_index=True)
    if not ranked_df.empty:
        csv_bytes = ranked_df.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Download Candidate Summary (CSV)",
            data=csv_bytes,
            file_name="recruitment_copilot_summary.csv",
            mime="text/csv",
            type="primary",
        )

    st.divider()
    st.markdown("### Milestone 4 User Acceptance Testing (Target ≥ 85%)")
    fb_c1, fb_c2 = st.columns(2)
    with fb_c1:
        rating = st.slider("Usability Rating (1–5)", min_value=1, max_value=5, value=5)
        module = st.selectbox("Evaluated Module", NAV_PAGES)
        comment = st.text_input("Optional UAT Comment")
        if st.button("Submit UAT Feedback"):
            try:
                res = save_feedback_entry(rating=rating, comment=comment, module=module)
                st.success(f"Feedback saved (Satisfaction: {res['summary']['satisfaction_pct']}%).")
            except Exception:
                st.session_state.uat_ratings.append(rating)
                st.success("Feedback saved in current session.")
    with fb_c2:
        try:
            uat = get_feedback_summary()
        except Exception:
            uat = calculate_satisfaction_summary(st.session_state.uat_ratings)
        st.metric("User Satisfaction Score", f"{uat.get('satisfaction_pct', 0)}%", delta="Target ≥ 85%")
        st.write(f"Total Ratings: **{uat.get('total_responses', 0)}**")


def main() -> None:
    _init_session_state()
    if not st.session_state.logged_in:
        _render_login_gate()
        return

    resources = load_ai_resources()
    user = st.session_state.get("auth_user") or {}

    with st.sidebar:
        st.markdown("## Recruitment Copilot")
        st.caption(f"Signed in: **{user.get('full_name') or user.get('email')}** (`{user.get('role', 'hr_manager')}`)")
        selected_page = st.sidebar.selectbox("Navigation", NAV_PAGES)
        st.divider()
        st.caption(f"Embedding: `{resources['embedding_backend']}`")
        st.caption(f"Speech: `{resources['whisper_status']}`")
        if st.button("Logout", width="stretch"):
            for k in ("logged_in", "auth_token", "auth_user", "auth_source", "latest_ranked_df", "latest_ranked_raw"):
                st.session_state[k] = False if k == "logged_in" else ("" if k in {"auth_token", "auth_source"} else ({} if k == "auth_user" else None))
            st.rerun()

    snapshot = _load_platform_snapshot()
    st.title("Recruitment Copilot — Executive & Screening Dashboard")
    st.caption(f"Data Source: `{snapshot['mode']}` · Embedding Engine: `{resources['embedding_backend']}`")

    if selected_page == "Dashboard":
        _render_dashboard_page(snapshot)
    elif selected_page == "Resume Screening":
        _render_resume_screening_page(snapshot)
    elif selected_page == "Candidate Matching":
        _render_candidate_matching_page(snapshot)
    elif selected_page == "Interview Assistant":
        _render_interview_assistant_page(snapshot)
    elif selected_page == "Voice Screening":
        _render_voice_screening_page(snapshot)
    elif selected_page == "Analytics":
        _render_analytics_page(snapshot)
    elif selected_page == "Reports":
        _render_reports_page(snapshot)


if __name__ == "__main__":
    main()
