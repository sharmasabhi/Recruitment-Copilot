from collections import Counter
import csv
import io
import json
import os
from pathlib import Path
import platform
import time
from typing import Any
import urllib.request
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth import require_admin, require_hr_manager, require_hr_or_admin
from app.candidate_data import fetch_all_hydrated_candidates, fetch_hydrated_candidate_detail
from app.db import get_db_connection
from app.m4_store import (
    ensure_milestone4_tables,
    fetch_recent_candidate_activity,
    get_feature_flags,
    log_candidate_activity,
    update_feature_flags,
)
from app.parser.extract import parse_text
from app.routes.matching import (
    get_active_job,
    get_matching_summary,
    get_skill_gap_trends,
    remove_cached_report,
)
from ats.sync import list_ats_providers
from feedback_service import get_feedback_summary
from interview.db_store import ensure_milestone3_tables
from matching.embeddings import active_embedding_backend
from matching.evaluate import evaluate_candidate
from matching.normalizer import normalize_skill
from voice_screener import get_speech_service_health

_SERVICE_STARTED_AT = time.monotonic()

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _profile_status_label(completion: int | None) -> str:
    val = completion or 0
    if val >= 80:
        return "Completed"
    if val > 10:
        return "In Progress"
    return "Pending"


@router.get("/overview")
def admin_overview(admin_user: dict = Depends(require_hr_or_admin)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE role = 'candidate') AS total_candidates,
                    COUNT(*) FILTER (WHERE role = 'hr_manager') AS total_hr_managers,
                    COUNT(*) FILTER (WHERE role = 'admin') AS total_admins,
                    COUNT(*) AS total_users
                FROM public.users
                """
            )
            user_stats = cur.fetchone() or {}

            cur.execute(
                """
                SELECT COUNT(*) AS profiles_created
                FROM public.profiles
                WHERE role = 'candidate'
                  AND (
                    profile_completion > 10
                    OR COALESCE(phone, '') <> ''
                    OR COALESCE(location, '') <> ''
                    OR COALESCE(summary, '') <> ''
                  )
                """
            )
            profile_stats = cur.fetchone() or {}

            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_resumes,
                    COUNT(*) FILTER (WHERE upload_status = 'parsed') AS parsed_resumes,
                    COUNT(*) FILTER (WHERE upload_status = 'failed') AS failed_resumes
                FROM public.resumes
                """
            )
            resume_stats = cur.fetchone() or {}

            cur.execute(
                """
                SELECT u.id::text AS id,
                       u.full_name,
                       u.email,
                       u.created_at,
                       COALESCE(p.profile_completion, 0) AS profile_completion,
                       lr.upload_status AS resume_status,
                       lr.file_name AS latest_resume_name
                FROM public.users u
                LEFT JOIN public.profiles p ON p.id = u.id
                LEFT JOIN LATERAL (
                    SELECT r.upload_status, r.file_name
                    FROM public.resumes r
                    WHERE r.candidate_id = u.id
                    ORDER BY r.created_at DESC
                    LIMIT 1
                ) lr ON TRUE
                WHERE u.role = 'candidate'
                ORDER BY u.created_at DESC
                LIMIT 8
                """
            )
            recent_candidates = cur.fetchall()
            for row in recent_candidates:
                row["profile_status"] = _profile_status_label(row.get("profile_completion"))
                row["resume_status"] = row.get("resume_status") or "not_uploaded"

            cur.execute(
                """
                SELECT r.id::text AS id,
                       r.candidate_id::text AS candidate_id,
                       u.full_name AS candidate_name,
                       u.email AS candidate_email,
                       r.file_name,
                       r.file_type,
                       r.upload_status,
                       r.created_at,
                       r.parsed_at
                FROM public.resumes r
                LEFT JOIN public.users u ON u.id = r.candidate_id
                ORDER BY r.created_at DESC
                LIMIT 8
                """
            )
            recent_resume_activity = cur.fetchall()

    hydrated_all = fetch_all_hydrated_candidates()
    skills_by_id = {c["id"]: c.get("skills") or [] for c in hydrated_all}
    for row in recent_candidates:
        row["profile_status"] = _profile_status_label(row.get("profile_completion"))
        row["resume_status"] = row.get("resume_status") or "not_uploaded"
        row["skills"] = skills_by_id.get(row["id"], [])[:6]

    match_summary = get_matching_summary()
    ensure_milestone3_tables()
    ensure_milestone4_tables()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_interviews,
                    COUNT(*) FILTER (WHERE overall_score >= 70 OR recommendation IN ('Strong Hire', 'Hire')) AS selected_count
                FROM public.interview_reports
                """
            )
            int_row = cur.fetchone() or {}
            cur.execute("SELECT COUNT(*) AS voice_count FROM public.voice_screenings")
            voice_row = cur.fetchone() or {}

    total_interviews = int(int_row.get("total_interviews") or 0)
    selected_interviews = int(int_row.get("selected_count") or 0)
    hiring_success_rate = round((selected_interviews / total_interviews) * 100.0, 1) if total_interviews else 0.0
    fb_summary = get_feedback_summary(limit=5)

    total_resumes_cnt = int(resume_stats.get("total_resumes") or 0)
    parsed_resumes_cnt = int(resume_stats.get("parsed_resumes") or 0)
    parser_success_rate = round((parsed_resumes_cnt / total_resumes_cnt) * 100.0, 1) if total_resumes_cnt else 100.0
    flags = get_feature_flags()
    speech_health = get_speech_service_health(flags)
    active_flags_count = sum(
        1 for key in ("voice_screening_enabled", "whisper_local_enabled") if flags.get(key)
    )

    return {
        "admin": admin_user,
        "stats": {
            "total_candidates": user_stats.get("total_candidates", 0),
            "total_hr_managers": user_stats.get("total_hr_managers", 0),
            "total_admins": user_stats.get("total_admins", 0),
            "total_users": user_stats.get("total_users", 0),
            "profiles_created": profile_stats.get("profiles_created", 0),
            "total_resumes": total_resumes_cnt,
            "parsed_resumes": parsed_resumes_cnt,
            "failed_resumes": resume_stats.get("failed_resumes", 0),
            "parser_success_rate": parser_success_rate,
            "avg_match_score": match_summary["avg_match_score"],
            "active_job_descriptions": match_summary["active_job_descriptions"],
            "embedding_backend": active_embedding_backend(),
            "interviews_completed": total_interviews,
            "hiring_success_rate": hiring_success_rate,
            "user_satisfaction_pct": fb_summary["satisfaction_pct"],
            "feedback_responses": fb_summary["total_responses"],
            "voice_screenings_count": int(voice_row.get("voice_count") or 0),
            "active_feature_flags_count": active_flags_count,
            "voice_screening_enabled": bool(flags.get("voice_screening_enabled", True)),
            "service_health_status": "Healthy" if speech_health["status"] != "Degraded" else "Degraded",
        },
        "recent_candidates": recent_candidates,
        "recent_candidate_activity": fetch_recent_candidate_activity(limit=8),
        "recent_resume_activity": recent_resume_activity,
    }


@router.get("/candidate-activity")
def list_candidate_activity(
    limit: int = Query(default=8, ge=1, le=50),
    _hr_or_admin: dict = Depends(require_hr_or_admin),
):
    return {"events": fetch_recent_candidate_activity(limit=limit)}


@router.get("/candidates")
def list_candidates(
    q: str = Query(default="", max_length=120),
    admin_user: dict = Depends(require_hr_manager),
):
    search = q.strip()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if search:
                like = f"%{search}%"
                cur.execute(
                    """
                    SELECT u.id::text AS id,
                           u.full_name,
                           u.email,
                           u.role,
                           p.phone,
                           p.location,
                           COALESCE(p.profile_completion, 0) AS profile_completion,
                           u.created_at,
                           p.updated_at,
                           lr.upload_status AS resume_status,
                           lr.file_name AS latest_resume_name
                    FROM public.users u
                    LEFT JOIN public.profiles p ON p.id = u.id
                    LEFT JOIN LATERAL (
                        SELECT r.upload_status, r.file_name
                        FROM public.resumes r
                        WHERE r.candidate_id = u.id
                        ORDER BY r.created_at DESC
                        LIMIT 1
                    ) lr ON TRUE
                    WHERE u.role = 'candidate'
                      AND (u.full_name ILIKE %s OR u.email ILIKE %s)
                    ORDER BY u.created_at DESC
                    """,
                    (like, like),
                )
            else:
                cur.execute(
                    """
                    SELECT u.id::text AS id,
                           u.full_name,
                           u.email,
                           u.role,
                           p.phone,
                           p.location,
                           COALESCE(p.profile_completion, 0) AS profile_completion,
                           u.created_at,
                           p.updated_at,
                           lr.upload_status AS resume_status,
                           lr.file_name AS latest_resume_name
                    FROM public.users u
                    LEFT JOIN public.profiles p ON p.id = u.id
                    LEFT JOIN LATERAL (
                        SELECT r.upload_status, r.file_name
                        FROM public.resumes r
                        WHERE r.candidate_id = u.id
                        ORDER BY r.created_at DESC
                        LIMIT 1
                    ) lr ON TRUE
                    WHERE u.role = 'candidate'
                    ORDER BY u.created_at DESC
                    """
                )
            candidates = cur.fetchall()
            hydrated_all = fetch_all_hydrated_candidates()
            skills_by_id = {c["id"]: c.get("skills") or [] for c in hydrated_all}
            for row in candidates:
                row["profile_status"] = _profile_status_label(row.get("profile_completion"))
                row["resume_status"] = row.get("resume_status") or "not_uploaded"
                row["skills"] = skills_by_id.get(row["id"], [])
    return {"admin_id": admin_user["id"], "candidates": candidates}


@router.get("/candidates/{candidate_id}")
def get_candidate_detail(candidate_id: str, _hr_user: dict = Depends(require_hr_manager)):
    hydrated = fetch_hydrated_candidate_detail(candidate_id)
    if not hydrated:
        raise HTTPException(status_code=404, detail="Candidate not found.")

    active_job = get_active_job()
    skill_gap_report = None
    if active_job:
        p = hydrated["profile"]
        evaluated = evaluate_candidate(
            {
                "id": p["id"],
                "full_name": p["full_name"],
                "email": p["email"],
                "summary": p.get("summary"),
                "skills": [s["skill_name"] for s in hydrated["skills"]],
                "education": hydrated["education"],
                "experience": hydrated["experience"],
                "projects": hydrated["projects"],
                "certifications": hydrated["certifications"],
                "resume_text": hydrated.get("resume_text") or "",
                "experience_years": hydrated.get("experience_years"),
            },
            active_job,
        )
        skill_gap_report = {
            **evaluated["skill_gap_report"],
            "details": evaluated,
        }

    return {
        "profile": hydrated["profile"],
        "skills": hydrated["skills"],
        "education": hydrated["education"],
        "experience": hydrated["experience"],
        "work_experience": hydrated["work_experience"],
        "projects": hydrated["projects"],
        "certifications": hydrated["certifications"],
        "resumes": hydrated["resumes"],
        "resume_history": hydrated["resume_history"],
        "experience_years": hydrated["experience_years"],
        "skill_gap_report": skill_gap_report,
    }


def _cascade_delete_candidate_in_tx(cur, candidate_uuid: str) -> list[str]:
    """Delete a non-admin candidate's child records, profile, and user row inside an open DB transaction."""
    cur.execute(
        "SELECT file_path FROM public.resumes WHERE candidate_id = %s::uuid AND COALESCE(file_path, '') <> ''",
        (candidate_uuid,),
    )
    file_paths = [row["file_path"] for row in cur.fetchall() if row.get("file_path")]

    for tbl in ("skills", "education", "experience", "projects", "certifications", "resumes"):
        cur.execute(f"DELETE FROM public.{tbl} WHERE candidate_id = %s::uuid", (candidate_uuid,))

    cur.execute("DELETE FROM public.profiles WHERE id = %s::uuid", (candidate_uuid,))
    cur.execute("DELETE FROM public.users WHERE id = %s::uuid AND role = 'candidate'", (candidate_uuid,))
    return file_paths


def _cleanup_uploaded_files(file_paths: list[str]) -> None:
    upload_root = (Path(__file__).resolve().parents[2] / "uploads").resolve()
    for raw_path in file_paths:
        try:
            candidate_file = Path(raw_path).resolve()
            if candidate_file.is_file() and upload_root in candidate_file.parents:
                candidate_file.unlink()
        except OSError:
            pass


@router.delete("/candidates/{candidate_id}")
def delete_candidate(candidate_id: str, hr_user: dict = Depends(require_hr_manager)):
    """Permanently delete a non-privileged candidate and all child records in a safe transaction."""
    try:
        parsed_uuid = str(uuid.UUID(candidate_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid candidate ID.") from exc

    if parsed_uuid == str(hr_user.get("id")):
        raise HTTPException(status_code=403, detail="Your own account cannot be deleted.")

    file_paths: list[str] = []

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, full_name, email, role FROM public.users WHERE id = %s::uuid",
                (parsed_uuid,),
            )
            target = cur.fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="Candidate not found.")

            if target.get("role") in {"admin", "hr_manager"} or (target.get("email") or "").strip().lower() in {"admin@resume.com", "hr@resume.com"}:
                raise HTTPException(status_code=403, detail="Privileged accounts cannot be deleted.")

            file_paths = _cascade_delete_candidate_in_tx(cur, parsed_uuid)
            log_candidate_activity(
                cur=cur,
                candidate_id=None,
                candidate_name=target.get("full_name") or "",
                candidate_email=target.get("email") or "",
                event_type="account_deleted",
                action_label="Deleted",
                description="Deleted account",
            )
        conn.commit()

    _cleanup_uploaded_files(file_paths)
    remove_cached_report(parsed_uuid)
    return {"status": "ok", "message": "Candidate deleted successfully", "candidate_id": parsed_uuid}


@router.delete("/interview-reports/{report_id}")
def delete_interview_report(
    report_id: str,
    candidate_id: str | None = Query(default=None),
    candidate_email: str | None = Query(default=None),
    payload: dict[str, Any] | None = Body(default=None),
    admin_user: dict = Depends(require_hr_or_admin),
):
    """Delete an interview report, its linked session, and any matching non-admin candidate profile."""
    try:
        parsed_report_id = str(uuid.UUID(report_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid interview report ID.") from exc

    ensure_milestone3_tables()
    body = payload if isinstance(payload, dict) else {}
    hint_cid = candidate_id or body.get("candidate_id")
    hint_email = (candidate_email or body.get("candidate_email") or "").strip().lower()

    file_paths: list[str] = []
    deleted_candidate_id: str | None = None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, session_id::text AS session_id,
                       candidate_id::text AS candidate_id, candidate_email
                FROM public.interview_reports
                WHERE id = %s::uuid
                """,
                (parsed_report_id,),
            )
            report = cur.fetchone()
            if not report:
                raise HTTPException(status_code=404, detail="Interview report not found.")

            session_id = report.get("session_id")
            lookup_cid = report.get("candidate_id") or hint_cid
            lookup_email = (report.get("candidate_email") or hint_email or "").strip().lower()

            target = None
            if lookup_cid:
                try:
                    valid_cid = str(uuid.UUID(str(lookup_cid)))
                    cur.execute(
                        "SELECT id::text AS id, full_name, email, role FROM public.users WHERE id = %s::uuid",
                        (valid_cid,),
                    )
                    target = cur.fetchone()
                except ValueError:
                    target = None

            if not target and lookup_email and lookup_email != "admin@resume.com":
                cur.execute(
                    "SELECT id::text AS id, full_name, email, role FROM public.users WHERE LOWER(email) = %s",
                    (lookup_email,),
                )
                target = cur.fetchone()

            cur.execute("DELETE FROM public.interview_reports WHERE id = %s::uuid", (parsed_report_id,))
            if session_id:
                cur.execute("DELETE FROM public.interview_sessions WHERE id = %s::uuid", (session_id,))

            if target:
                target_email = (target.get("email") or "").strip().lower()
                is_admin_target = (
                    target.get("role") in {"admin", "hr_manager"}
                    or target_email in {"admin@resume.com", "hr@resume.com"}
                    or str(target.get("id")) == str(admin_user.get("id"))
                )
                if not is_admin_target:
                    deleted_candidate_id = str(target["id"])
                    file_paths = _cascade_delete_candidate_in_tx(cur, deleted_candidate_id)
                    log_candidate_activity(
                        cur=cur,
                        candidate_id=None,
                        candidate_name=target.get("full_name") or "",
                        candidate_email=target.get("email") or "",
                        event_type="account_deleted",
                        action_label="Deleted",
                        description="Deleted account",
                    )
        conn.commit()

    if deleted_candidate_id:
        _cleanup_uploaded_files(file_paths)
        remove_cached_report(deleted_candidate_id)

    return {
        "status": "ok",
        "message": "Interview report and candidate profile deleted successfully",
        "report_id": parsed_report_id,
        "deleted_candidate_id": deleted_candidate_id,
        "candidate_deleted": bool(deleted_candidate_id),
    }


@router.get("/resumes")
def list_resumes(admin_user: dict = Depends(require_hr_or_admin)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT r.id::text AS id, r.candidate_id::text AS candidate_id,
                       u.full_name AS candidate_name, u.email AS candidate_email,
                       r.file_name, r.file_type, r.upload_status, r.error_message,
                       COALESCE(r.parsed_data->'skills', '[]'::jsonb) AS extracted_skills,
                       COALESCE(r.parsed_data->>'full_name', '') AS parsed_name,
                       COALESCE(r.parsed_data->>'email', '') AS parsed_email,
                       r.created_at, r.parsed_at
                FROM public.resumes r
                LEFT JOIN public.users u ON u.id = r.candidate_id
                ORDER BY r.created_at DESC
                """
            )
            resumes = cur.fetchall()
    return {"admin_id": admin_user["id"], "resumes": resumes}


@router.get("/analytics")
def admin_analytics(_hr_user: dict = Depends(require_hr_manager)):
    """Return distinct recruitment pipeline funnel, interview performance, skill-gap trends, and ATS connector metrics."""
    ensure_milestone3_tables()
    ensure_milestone4_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH ats_emails AS (
                    SELECT DISTINCT LOWER(candidate_email) AS email
                    FROM public.ats_sync_logs
                    WHERE action = 'Candidate Sync' AND COALESCE(candidate_email, '') <> ''
                )
                SELECT
                    COUNT(*) FILTER (WHERE u.role = 'candidate') AS total_candidates,
                    COUNT(*) FILTER (WHERE u.role = 'candidate' AND ae.email IS NOT NULL) AS ats_imported_candidates,
                    COUNT(*) FILTER (WHERE u.role = 'candidate' AND ae.email IS NULL) AS direct_candidates
                FROM public.users u
                LEFT JOIN ats_emails ae ON LOWER(u.email) = ae.email
                """
            )
            pool = cur.fetchone() or {}

            cur.execute(
                """
                SELECT
                    COUNT(DISTINCT candidate_id) FILTER (WHERE upload_status = 'parsed') AS parsed_candidates,
                    COUNT(*) FILTER (WHERE upload_status = 'parsed') AS parsed_resumes,
                    COUNT(*) AS total_resumes
                FROM public.resumes
                """
            )
            resumes = cur.fetchone() or {}

            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_interviews,
                    COUNT(DISTINCT LOWER(COALESCE(NULLIF(candidate_email, ''), candidate_name))) AS unique_interviewed_candidates,
                    COALESCE(ROUND(AVG(overall_score), 1), 0) AS avg_score,
                    COALESCE(ROUND(AVG(technical_score), 1), 0) AS avg_technical,
                    COALESCE(ROUND(AVG(clarity_score), 1), 0) AS avg_clarity,
                    COALESCE(ROUND(AVG(completeness_score), 1), 0) AS avg_completeness,
                    COUNT(*) FILTER (WHERE overall_score >= 70 OR recommendation IN ('Strong Hire', 'Hire')) AS selected_count,
                    COUNT(*) FILTER (WHERE overall_score < 70 AND recommendation NOT IN ('Strong Hire', 'Hire')) AS hold_count
                FROM public.interview_reports
                """
            )
            int_summary = cur.fetchone() or {}

            cur.execute(
                """
                SELECT
                    COALESCE(ir.candidate_id::text, u.id::text) AS candidate_id,
                    COALESCE(NULLIF(TRIM(ir.candidate_name), ''), u.full_name, 'Candidate') AS name,
                    COALESCE(NULLIF(TRIM(ir.candidate_email), ''), u.email, '') AS email,
                    ir.job_role AS role,
                    COALESCE(NULLIF(ir.difficulty, ''), 'Medium') AS difficulty,
                    ROUND(ir.overall_score, 1) AS score,
                    COALESCE(ir.recommendation, '') AS recommendation
                FROM public.interview_reports ir
                LEFT JOIN public.users u
                  ON u.id = ir.candidate_id
                  OR (ir.candidate_id IS NULL AND NULLIF(LOWER(TRIM(ir.candidate_email)), '') = LOWER(u.email))
                ORDER BY ir.overall_score DESC, ir.created_at DESC
                """
            )
            candidates_by_group: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for cand_row in cur.fetchall():
                c_score = float(cand_row.get("score") or 0)
                rec_lower = (cand_row.get("recommendation") or "").strip().lower()
                if "reject" in rec_lower:
                    outcome = "Rejected"
                elif c_score >= 70.0 or rec_lower in {"strong hire", "hire", "selected"}:
                    outcome = "Selected"
                else:
                    outcome = "Hold"

                key = (cand_row["role"], cand_row["difficulty"])
                candidates_by_group.setdefault(key, []).append(
                    {
                        "candidate_id": cand_row.get("candidate_id"),
                        "name": (cand_row.get("name") or "").strip() or "Candidate",
                        "email": (cand_row.get("email") or "").strip(),
                        "score": c_score,
                        "outcome": outcome,
                    }
                )

            cur.execute(
                """
                SELECT
                    job_role AS role,
                    COALESCE(NULLIF(difficulty, ''), 'Medium') AS difficulty,
                    COUNT(*) AS count,
                    ROUND(AVG(overall_score), 1) AS avg_score,
                    ROUND(AVG(technical_score), 1) AS avg_technical,
                    ROUND(AVG(clarity_score), 1) AS avg_clarity,
                    ROUND(AVG(completeness_score), 1) AS avg_completeness,
                    COUNT(*) FILTER (WHERE overall_score >= 70 OR recommendation IN ('Strong Hire', 'Hire')) AS selected_count,
                    COUNT(*) FILTER (WHERE overall_score < 70 AND recommendation NOT IN ('Strong Hire', 'Hire')) AS hold_count
                FROM public.interview_reports
                GROUP BY job_role, COALESCE(NULLIF(difficulty, ''), 'Medium')
                ORDER BY COUNT(*) DESC, avg_score DESC
                """
            )
            by_role_diff = []
            for r in cur.fetchall():
                group_candidates = candidates_by_group.get((r["role"], r["difficulty"]), [])
                top_cand = group_candidates[0] if group_candidates else None
                by_role_diff.append(
                    {
                        "role": r["role"],
                        "difficulty": r["difficulty"],
                        "count": int(r["count"] or 0),
                        "avg_score": float(r["avg_score"] or 0),
                        "avg_technical": float(r["avg_technical"] or 0),
                        "avg_clarity": float(r["avg_clarity"] or 0),
                        "avg_completeness": float(r["avg_completeness"] or 0),
                        "selected_count": int(r["selected_count"] or 0),
                        "hold_count": int(r["hold_count"] or 0),
                        "candidates": group_candidates,
                        "top_candidate": (
                            {
                                "name": top_cand["name"],
                                "email": top_cand["email"],
                                "score": top_cand["score"],
                            }
                            if top_cand
                            else None
                        ),
                    }
                )

            cur.execute(
                """
                SELECT
                    COUNT(*) AS voice_count,
                    COALESCE(ROUND(AVG(voice_score), 1), 0) AS avg_voice_score,
                    COALESCE(ROUND(AVG(final_score), 1), 0) AS avg_final_score
                FROM public.voice_screenings
                """
            )
            voice_stats = cur.fetchone() or {}

            cur.execute("SELECT missing_concepts FROM public.interview_reports")
            int_missing_counts: Counter = Counter()
            for r in cur.fetchall():
                for c in (r.get("missing_concepts") or []):
                    clean = normalize_skill(str(c or ""))
                    if clean:
                        int_missing_counts[clean] += 1

    ats_providers = list_ats_providers()
    ats_updates_pushed = sum(int(p.get("interview_update_count") or 0) for p in ats_providers)
    match_summary = get_matching_summary()
    skill_gap_trends = get_skill_gap_trends(limit=8)
    if not skill_gap_trends and int_missing_counts:
        tot_int = max(1, int(int_summary.get("total_interviews") or 0))
        skill_gap_trends = [
            {
                "skill": sk,
                "missing_count": cnt,
                "affected_pct": round((cnt / tot_int) * 100.0, 1),
            }
            for sk, cnt in int_missing_counts.most_common(8)
        ]
    fb_summary = get_feedback_summary(limit=10)

    total_candidates = int(pool.get("total_candidates") or 0)
    direct_candidates = int(pool.get("direct_candidates") or 0)
    ats_imported_candidates = int(pool.get("ats_imported_candidates") or 0)
    parsed_candidates = int(resumes.get("parsed_candidates") or 0)
    total_interviews = int(int_summary.get("total_interviews") or 0)
    interview_candidates = int(int_summary.get("unique_interviewed_candidates") or 0)
    selected_count = int(int_summary.get("selected_count") or 0)
    hold_count = int(int_summary.get("hold_count") or 0)

    ai_matched_top_fit = int(match_summary.get("qualified_count") or 0)

    return {
        "summary": {
            "total_candidates": total_candidates,
            "direct_candidates": direct_candidates,
            "ats_imported_candidates": ats_imported_candidates,
            "parsed_candidates": parsed_candidates,
            "parsed_resumes": int(resumes.get("parsed_resumes") or 0),
            "total_resumes": int(resumes.get("total_resumes") or 0),
            "ai_evaluated_count": int(match_summary.get("evaluated_count") or 0),
            "ai_qualified_count": ai_matched_top_fit,
            "strong_fit_count": int(match_summary.get("strong_fit_count") or 0),
            "moderate_fit_count": int(match_summary.get("moderate_fit_count") or 0),
            "qualification_rate": float(match_summary.get("qualification_rate") or 0.0),
            "avg_match_score": match_summary.get("avg_match_score"),
            "total_interviews": total_interviews,
            "unique_interviewed_candidates": interview_candidates,
            "avg_interview_score": float(int_summary.get("avg_score") or 0.0),
            "avg_technical_score": float(int_summary.get("avg_technical") or 0.0),
            "avg_clarity_score": float(int_summary.get("avg_clarity") or 0.0),
            "avg_completeness_score": float(int_summary.get("avg_completeness") or 0.0),
            "selected_count": selected_count,
            "hold_count": hold_count,
            "ats_updates_pushed": ats_updates_pushed,
            "voice_screenings_count": int(voice_stats.get("voice_count") or 0),
            "avg_voice_score": float(voice_stats.get("avg_voice_score") or 0.0),
            "avg_final_score": float(voice_stats.get("avg_final_score") or 0.0),
            "user_satisfaction_pct": fb_summary["satisfaction_pct"],
            "feedback_responses": fb_summary["total_responses"],
        },
        "skill_gap_trends": skill_gap_trends,
        "feedback_summary": {
            "total_responses": fb_summary["total_responses"],
            "avg_rating": fb_summary["avg_rating"],
            "satisfaction_pct": fb_summary["satisfaction_pct"],
            "target_pct": fb_summary["target_pct"],
            "target_met": fb_summary["target_met"],
        },
        "funnel": [
            {"stage": "Sourced / Registered", "count": total_candidates, "pct": 100.0 if total_candidates else 0.0},
            {
                "stage": "Resume Parsed",
                "count": parsed_candidates,
                "pct": round((parsed_candidates / total_candidates) * 100.0, 1) if total_candidates else 0.0,
            },
            {
                "stage": "AI Matched (Top Fit >= 60%)",
                "count": ai_matched_top_fit,
                "pct": round((ai_matched_top_fit / total_candidates) * 100.0, 1) if total_candidates else 0.0,
            },
            {
                "stage": "Interview Evaluated",
                "count": interview_candidates,
                "pct": round((interview_candidates / total_candidates) * 100.0, 1) if total_candidates else 0.0,
            },
            {
                "stage": "Selected / Next Round",
                "count": selected_count,
                "pct": round((selected_count / total_interviews) * 100.0, 1) if total_interviews else 0.0,
            },
            {
                "stage": "Hold / Rejected",
                "count": hold_count,
                "pct": round((hold_count / total_interviews) * 100.0, 1) if total_interviews else 0.0,
            },
        ],
        "interview_by_role_difficulty": by_role_diff,
        "ats_connector_breakdown": [
            {
                "provider": p["provider"],
                "display_name": p["display_name"],
                "mode": p["mode"],
                "candidate_sync_count": int(p.get("candidate_sync_count") or 0),
                "interview_update_count": int(p.get("interview_update_count") or 0),
                "total_events": int(p.get("synced_count") or 0),
            }
            for p in ats_providers
        ],
    }


# ── SYSTEM ADMIN GOVERNANCE ENDPOINTS (MILESTONE 4) ──────────────────────────
class AdminUserPatchRequest(BaseModel):
    role: str | None = Field(default=None)
    is_active: bool | None = Field(default=None)


class FeatureFlagsPatchRequest(BaseModel):
    voice_screening_enabled: bool | None = Field(default=None)
    whisper_local_enabled: bool | None = Field(default=None)
    audio_storage_limit_mb: int | None = Field(default=None, ge=1, le=100)
    audio_retention_days: int | None = Field(default=None, ge=1, le=365)


@router.get("/users")
def admin_list_users(
    role: str = Query(default="all", max_length=40),
    q: str = Query(default="", max_length=120),
    _admin_user: dict = Depends(require_admin),
):
    """List strict account metadata across admin, hr_manager, and candidate roles (no resume/hiring data)."""
    ensure_milestone4_tables()
    clean_role = role.strip().lower()
    search = q.strip()
    clauses: list[str] = []
    params: list[Any] = []
    if clean_role in {"admin", "hr_manager", "candidate"}:
        clauses.append("u.role = %s")
        params.append(clean_role)
    if search:
        like = f"%{search}%"
        clauses.append("(u.full_name ILIKE %s OR u.email ILIKE %s)")
        params.extend([like, like])
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT u.id::text AS id,
                       u.full_name AS name,
                       u.email,
                       u.role,
                       COALESCE(u.is_active, TRUE) AS is_active,
                       u.created_at,
                       COALESCE(u.last_active_at, u.created_at) AS last_active
                FROM public.users u
                {where_sql}
                ORDER BY u.created_at DESC
                """,
                tuple(params),
            )
            users = cur.fetchall()

            cur.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE role = 'admin') AS admin,
                    COUNT(*) FILTER (WHERE role = 'hr_manager') AS hr_manager,
                    COUNT(*) FILTER (WHERE role = 'candidate') AS candidate,
                    COUNT(*) FILTER (WHERE COALESCE(is_active, TRUE) = TRUE) AS active
                FROM public.users
                """
            )
            counts = cur.fetchone() or {}

    return {
        "users": users,
        "counts": {
            "total": int(counts.get("total") or 0),
            "admin": int(counts.get("admin") or 0),
            "hr_manager": int(counts.get("hr_manager") or 0),
            "candidate": int(counts.get("candidate") or 0),
            "active": int(counts.get("active") or 0),
        },
    }


@router.patch("/users/{user_id}")
def admin_update_user(
    user_id: str,
    body: AdminUserPatchRequest,
    admin_user: dict = Depends(require_admin),
):
    """Safely update a user's role or active status while protecting the signed-in admin."""
    ensure_milestone4_tables()
    try:
        target_uuid = str(uuid.UUID(user_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid user ID.") from exc

    if body.role is not None and body.role not in {"admin", "hr_manager", "candidate"}:
        raise HTTPException(status_code=400, detail="Role must be admin, hr_manager, or candidate.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, full_name, email, role, COALESCE(is_active, TRUE) AS is_active
                FROM public.users
                WHERE id = %s::uuid
                """,
                (target_uuid,),
            )
            target = cur.fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="User not found.")

            is_self = str(target["id"]) == str(admin_user.get("id"))
            is_primary_admin = (target.get("email") or "").strip().lower() == "admin@resume.com"

            if body.is_active is False and (is_self or is_primary_admin):
                raise HTTPException(status_code=403, detail="You cannot deactivate your own or the primary administrator account.")
            if body.role is not None and body.role != "admin" and (is_self or is_primary_admin):
                raise HTTPException(status_code=403, detail="You cannot demote your own or the primary administrator role.")

            next_role = body.role if body.role is not None else target["role"]
            next_active = body.is_active if body.is_active is not None else bool(target["is_active"])

            cur.execute(
                """
                UPDATE public.users
                SET role = %s,
                    is_active = %s
                WHERE id = %s::uuid
                RETURNING id::text AS id, full_name AS name, email, role,
                          COALESCE(is_active, TRUE) AS is_active, created_at,
                          COALESCE(last_active_at, created_at) AS last_active
                """,
                (next_role, next_active, target_uuid),
            )
            updated = cur.fetchone()
            cur.execute(
                "UPDATE public.profiles SET role = %s, updated_at = now() WHERE id = %s::uuid",
                (next_role, target_uuid),
            )
        conn.commit()

    return {"status": "ok", "user": updated}


@router.delete("/users/{user_id}")
def admin_delete_user(user_id: str, admin_user: dict = Depends(require_admin)):
    """Safely delete a test or duplicate account while preventing self-deletion or primary-admin deletion."""
    ensure_milestone4_tables()
    try:
        target_uuid = str(uuid.UUID(user_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid user ID.") from exc

    if str(target_uuid) == str(admin_user.get("id")):
        raise HTTPException(status_code=403, detail="You cannot delete your own active administrator account.")

    file_paths: list[str] = []
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, email, role FROM public.users WHERE id = %s::uuid",
                (target_uuid,),
            )
            target = cur.fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="User account not found.")

            target_email = (target.get("email") or "").strip().lower()
            if target_email in {"admin@resume.com", "hr@resume.com"}:
                raise HTTPException(status_code=403, detail="Primary system accounts cannot be deleted.")

            cur.execute(
                "SELECT file_path FROM public.resumes WHERE candidate_id = %s::uuid AND COALESCE(file_path, '') <> ''",
                (target_uuid,),
            )
            file_paths = [row["file_path"] for row in cur.fetchall() if row.get("file_path")]

            for tbl in ("skills", "education", "experience", "projects", "certifications", "resumes"):
                cur.execute(f"DELETE FROM public.{tbl} WHERE candidate_id = %s::uuid", (target_uuid,))

            cur.execute("DELETE FROM public.voice_screenings WHERE candidate_id = %s::uuid", (target_uuid,))
            cur.execute("DELETE FROM public.interview_reports WHERE candidate_id = %s::uuid", (target_uuid,))
            cur.execute("DELETE FROM public.interview_sessions WHERE candidate_id = %s::uuid", (target_uuid,))
            cur.execute("DELETE FROM public.profiles WHERE id = %s::uuid", (target_uuid,))
            cur.execute("DELETE FROM public.users WHERE id = %s::uuid", (target_uuid,))
        conn.commit()

    _cleanup_uploaded_files(file_paths)
    remove_cached_report(target_uuid)
    return {"status": "ok", "message": "User account deleted successfully", "id": target_uuid}


@router.get("/parser-logs")
def admin_parser_logs(
    status: str = Query(default="all", max_length=30),
    file_type: str = Query(default="all", max_length=20),
    limit: int = Query(default=100, ge=1, le=500),
    _admin_user: dict = Depends(require_admin),
):
    """Return read-only resume ingestion & parsing telemetry from public.resumes."""
    ensure_milestone4_tables()
    clean_status = status.strip().lower()
    clean_type = file_type.strip().lower()
    clauses: list[str] = []
    params: list[Any] = []
    if clean_status in {"parsed", "failed", "uploaded", "processing"}:
        clauses.append("r.upload_status = %s")
        params.append(clean_status)
    if clean_type in {"pdf", "docx"}:
        clauses.append("LOWER(r.file_type) = %s")
        params.append(clean_type)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT r.id::text AS id,
                       r.candidate_id::text AS candidate_id,
                       COALESCE(NULLIF(u.full_name, ''), NULLIF(r.parsed_data->>'full_name', ''), '—') AS candidate_name,
                       COALESCE(NULLIF(u.email, ''), NULLIF(r.parsed_data->>'email', ''), '') AS candidate_email,
                       r.file_name,
                       LOWER(r.file_type) AS file_type,
                       r.upload_status,
                       r.parse_duration_ms,
                       CASE WHEN r.parsed_data IS NOT NULL AND jsonb_typeof(r.parsed_data->'skills') = 'array'
                            THEN jsonb_array_length(r.parsed_data->'skills')
                            ELSE 0
                       END AS extracted_skill_count,
                       r.error_message,
                       (COALESCE(r.extracted_text, '') <> '') AS can_retry,
                       r.created_at,
                       r.parsed_at
                FROM public.resumes r
                LEFT JOIN public.users u ON u.id = r.candidate_id
                {where_sql}
                ORDER BY r.created_at DESC
                LIMIT %s
                """,
                tuple(params + [limit]),
            )
            logs = cur.fetchall()

            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_jobs,
                    COUNT(*) FILTER (WHERE upload_status = 'parsed') AS parsed_count,
                    COUNT(*) FILTER (WHERE upload_status = 'failed') AS failed_count,
                    ROUND(AVG(parse_duration_ms) FILTER (WHERE parse_duration_ms IS NOT NULL), 0) AS avg_latency_ms
                FROM public.resumes
                """
            )
            agg = cur.fetchone() or {}

    total_jobs = int(agg.get("total_jobs") or 0)
    parsed_cnt = int(agg.get("parsed_count") or 0)
    failed_cnt = int(agg.get("failed_count") or 0)
    return {
        "logs": logs,
        "summary": {
            "total_jobs": total_jobs,
            "parsed_count": parsed_cnt,
            "failed_count": failed_cnt,
            "success_rate_pct": round((parsed_cnt / total_jobs) * 100.0, 1) if total_jobs else 100.0,
            "avg_latency_ms": int(agg["avg_latency_ms"]) if agg.get("avg_latency_ms") is not None else None,
        },
    }


@router.post("/parser-logs/{resume_id}/retry")
def admin_retry_parser_log(
    resume_id: str,
    _admin_user: dict = Depends(require_admin),
):
    """Re-run text extraction parser against stored extracted_text for a failed or older resume record."""
    ensure_milestone4_tables()
    try:
        valid_id = str(uuid.UUID(resume_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid resume log ID.") from exc

    started = time.perf_counter()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, extracted_text FROM public.resumes WHERE id = %s::uuid",
                (valid_id,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Parser log entry not found.")
            raw_text = (row.get("extracted_text") or "").strip()
            if not raw_text:
                raise HTTPException(status_code=422, detail="No stored text available to retry parsing for this entry.")

            parsed = parse_text(raw_text)
            duration_ms = max(1, int(round((time.perf_counter() - started) * 1000)))
            cur.execute(
                """
                UPDATE public.resumes
                SET upload_status = 'parsed',
                    parsed_data = %s::jsonb,
                    error_message = NULL,
                    parse_duration_ms = %s,
                    parsed_at = now()
                WHERE id = %s::uuid
                """,
                (json.dumps(parsed), duration_ms, valid_id),
            )
        conn.commit()
    return {
        "status": "ok",
        "id": valid_id,
        "parse_duration_ms": duration_ms,
        "extracted_skill_count": len(parsed.get("skills") or []),
    }


@router.delete("/parser-logs/failed")
def admin_clear_failed_parser_logs(_admin_user: dict = Depends(require_admin)):
    """Remove failed ingestion log rows from public.resumes."""
    ensure_milestone4_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.resumes WHERE upload_status = 'failed'")
            cleared = cur.rowcount or 0
        conn.commit()
    return {"status": "ok", "cleared_count": cleared}


@router.get("/feature-flags")
def admin_get_feature_flags(_admin_user: dict = Depends(require_admin)):
    """Return persisted voice & system feature flags alongside speech-service health."""
    flags = get_feature_flags()
    return {
        "flags": flags,
        "speech_health": get_speech_service_health(flags),
    }


@router.patch("/feature-flags")
def admin_patch_feature_flags(
    body: FeatureFlagsPatchRequest,
    _admin_user: dict = Depends(require_admin),
):
    """Persist updated Admin voice screening toggles and retention/storage limits."""
    flags = update_feature_flags(body.model_dump(exclude_none=True))
    return {
        "status": "ok",
        "flags": flags,
        "speech_health": get_speech_service_health(flags),
    }


@router.get("/uat-audit")
def admin_uat_audit(
    limit: int = Query(default=200, ge=1, le=500),
    _admin_user: dict = Depends(require_admin),
):
    """Audit view reading directly from public.feedback_uat (single source of truth with HR Manager)."""
    summary = get_feedback_summary(limit=limit)
    return {
        "total_responses": summary["total_responses"],
        "avg_rating": summary["avg_rating"],
        "satisfaction_pct": summary["satisfaction_pct"],
        "target_pct": summary["target_pct"],
        "target_met": summary["target_met"],
        "rating_distribution": summary["rating_distribution"],
        "entries": summary.get("recent_feedback") or [],
    }


@router.get("/uat-audit/export")
def admin_export_uat_csv(_admin_user: dict = Depends(require_admin)):
    """Stream CSV export of all UAT satisfaction ratings & comments from public.feedback_uat."""
    summary = get_feedback_summary(limit=100)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, created_at, user_email, user_role, module, rating, comment
                FROM public.feedback_uat
                ORDER BY created_at DESC
                """
            )
            rows = cur.fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Timestamp", "User Email", "Role", "Module", "Rating", "Comment", "Aggregate Satisfaction (%)", "Target >=85% Met"])
    for idx, row in enumerate(rows):
        writer.writerow([
            row.get("id") or "",
            row["created_at"].isoformat() if row.get("created_at") else "",
            row.get("user_email") or "",
            row.get("user_role") or "",
            row.get("module") or "",
            row.get("rating") or "",
            (row.get("comment") or "").replace("\r", " ").replace("\n", " "),
            summary["satisfaction_pct"] if idx == 0 else "",
            "PASS" if (idx == 0 and summary["target_met"]) else ("BELOW TARGET" if idx == 0 else ""),
        ])

    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="uat-satisfaction-audit.csv"'},
    )


def _probe_streamlit(url: str) -> dict[str, Any]:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            return {"reachable": True, "status_code": resp.status}
    except Exception:
        return {"reachable": False, "status_code": None}


@router.get("/health")
def admin_deployment_health(_admin_user: dict = Depends(require_admin)):
    """Return real-time FastAPI uptime, PostgreSQL ping latency, engine health, and Streamlit status."""
    db_ok = False
    db_latency_ms = None
    db_error = None
    t0 = time.perf_counter()
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        db_ok = True
        db_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    except Exception as exc:
        db_error = str(exc)

    flags = get_feature_flags()
    speech_health = get_speech_service_health(flags)
    streamlit_url = os.getenv("STREAMLIT_URL", "http://localhost:8501").strip() or "http://localhost:8501"
    streamlit_probe = _probe_streamlit(streamlit_url)
    uptime_seconds = int(max(0, time.monotonic() - _SERVICE_STARTED_AT))

    return {
        "status": "Healthy" if db_ok else "Degraded",
        "release": "Milestone 4 · v1.0",
        "python_version": platform.python_version(),
        "uptime_seconds": uptime_seconds,
        "database": {
            "connected": db_ok,
            "latency_ms": db_latency_ms,
            "error": db_error,
        },
        "embedding_backend": active_embedding_backend(),
        "speech_service": speech_health,
        "voice_screening_enabled": bool(flags.get("voice_screening_enabled", True)),
        "streamlit": {
            "url": streamlit_url,
            "reachable": streamlit_probe["reachable"],
            "status_code": streamlit_probe["status_code"],
        },
    }


def purge_demo_logs_in_db(
    orphaned_only: bool = True,
    include_interviews: bool = False,
    dry_run: bool = False,
) -> dict[str, int]:
    """
    Safely preview or purge test voice screenings and ATS activity logs.

    Only runs when explicitly invoked via Admin purge endpoint or CLI helper—
    never triggered automatically on normal candidate deletion.
    """
    ensure_milestone3_tables()
    ensure_milestone4_tables()

    deleted_voice = 0
    deleted_ats = 0
    deleted_interviews = 0

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if dry_run:
                if orphaned_only:
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM public.voice_screenings v
                        WHERE NOT EXISTS (
                            SELECT 1 FROM public.users u
                            WHERE u.id = v.candidate_id
                               OR (COALESCE(v.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(v.candidate_email))
                        )
                        """
                    )
                    deleted_voice = int((cur.fetchone() or {}).get("cnt") or 0)
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM public.ats_sync_logs l
                        WHERE NOT EXISTS (
                            SELECT 1 FROM public.users u
                            WHERE COALESCE(l.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(l.candidate_email)
                        )
                        """
                    )
                    deleted_ats = int((cur.fetchone() or {}).get("cnt") or 0)
                    if include_interviews:
                        cur.execute(
                            """
                            SELECT COUNT(*) AS cnt FROM public.interview_reports r
                            WHERE NOT EXISTS (
                                SELECT 1 FROM public.users u
                                WHERE u.id = r.candidate_id
                                   OR (COALESCE(r.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(r.candidate_email))
                            )
                            """
                        )
                        deleted_interviews = int((cur.fetchone() or {}).get("cnt") or 0)
                else:
                    cur.execute("SELECT COUNT(*) AS cnt FROM public.voice_screenings")
                    deleted_voice = int((cur.fetchone() or {}).get("cnt") or 0)
                    cur.execute("SELECT COUNT(*) AS cnt FROM public.ats_sync_logs")
                    deleted_ats = int((cur.fetchone() or {}).get("cnt") or 0)
                    if include_interviews:
                        cur.execute("SELECT COUNT(*) AS cnt FROM public.interview_reports")
                        deleted_interviews = int((cur.fetchone() or {}).get("cnt") or 0)
                return {
                    "voice_screenings": deleted_voice,
                    "ats_sync_logs": deleted_ats,
                    "interview_reports": deleted_interviews,
                }

            if orphaned_only:
                cur.execute(
                    """
                    DELETE FROM public.voice_screenings v
                    WHERE NOT EXISTS (
                        SELECT 1 FROM public.users u
                        WHERE u.id = v.candidate_id
                           OR (COALESCE(v.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(v.candidate_email))
                    )
                    """
                )
                deleted_voice = int(cur.rowcount or 0)
                cur.execute(
                    """
                    DELETE FROM public.ats_sync_logs l
                    WHERE NOT EXISTS (
                        SELECT 1 FROM public.users u
                        WHERE COALESCE(l.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(l.candidate_email)
                    )
                    """
                )
                deleted_ats = int(cur.rowcount or 0)
                if include_interviews:
                    cur.execute(
                        """
                        DELETE FROM public.interview_reports r
                        WHERE NOT EXISTS (
                            SELECT 1 FROM public.users u
                            WHERE u.id = r.candidate_id
                               OR (COALESCE(r.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(r.candidate_email))
                        )
                        """
                    )
                    deleted_interviews = int(cur.rowcount or 0)
            else:
                cur.execute("DELETE FROM public.voice_screenings")
                deleted_voice = int(cur.rowcount or 0)
                cur.execute("DELETE FROM public.ats_sync_logs")
                deleted_ats = int(cur.rowcount or 0)
                cur.execute(
                    "UPDATE public.profiles SET voice_score = NULL, voice_transcript = NULL, final_score = NULL"
                )
                if include_interviews:
                    cur.execute("DELETE FROM public.interview_reports")
                    deleted_interviews = int(cur.rowcount or 0)
                    cur.execute("DELETE FROM public.interview_sessions")
        conn.commit()

    return {
        "voice_screenings": deleted_voice,
        "ats_sync_logs": deleted_ats,
        "interview_reports": deleted_interviews,
    }


class PurgeDemoLogsRequest(BaseModel):
    confirm_phrase: str = Field(..., min_length=1, max_length=64)
    orphaned_only: bool = True
    include_interviews: bool = False


@router.post("/demo/purge-logs")
def admin_purge_demo_logs(
    body: PurgeDemoLogsRequest,
    _admin_user: dict = Depends(require_admin),
):
    """Guarded Admin-only endpoint to purge stale demo voice screenings and ATS logs."""
    if body.confirm_phrase.strip() != "PURGE_DEMO_LOGS":
        raise HTTPException(
            status_code=400,
            detail="Confirmation failed. Pass confirm_phrase='PURGE_DEMO_LOGS' to proceed.",
        )
    counts = purge_demo_logs_in_db(
        orphaned_only=body.orphaned_only,
        include_interviews=body.include_interviews,
        dry_run=False,
    )
    return {
        "status": "ok",
        "orphaned_only": body.orphaned_only,
        "deleted": counts,
    }
