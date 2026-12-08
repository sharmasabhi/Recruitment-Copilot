from collections import Counter
from pathlib import Path
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth import require_admin
from app.candidate_data import fetch_all_hydrated_candidates, fetch_hydrated_candidate_detail
from app.db import get_db_connection
from app.routes.matching import get_active_job, get_matching_summary, remove_cached_report
from matching.embeddings import active_embedding_backend
from matching.evaluate import evaluate_candidate

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _profile_status_label(completion: int | None) -> str:
    val = completion or 0
    if val >= 80:
        return "Completed"
    if val > 10:
        return "In Progress"
    return "Pending"


@router.get("/overview")
def admin_overview(admin_user: dict = Depends(require_admin)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE role = 'candidate') AS total_candidates,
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

    return {
        "admin": admin_user,
        "stats": {
            "total_candidates": user_stats.get("total_candidates", 0),
            "total_admins": user_stats.get("total_admins", 0),
            "total_users": user_stats.get("total_users", 0),
            "profiles_created": profile_stats.get("profiles_created", 0),
            "total_resumes": resume_stats.get("total_resumes", 0),
            "parsed_resumes": resume_stats.get("parsed_resumes", 0),
            "failed_resumes": resume_stats.get("failed_resumes", 0),
            "avg_match_score": match_summary["avg_match_score"],
            "active_job_descriptions": match_summary["active_job_descriptions"],
            "embedding_backend": active_embedding_backend(),
        },
        "recent_candidates": recent_candidates,
        "recent_resume_activity": recent_resume_activity,
    }


@router.get("/candidates")
def list_candidates(
    q: str = Query(default="", max_length=120),
    admin_user: dict = Depends(require_admin),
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
def get_candidate_detail(candidate_id: str, _admin_user: dict = Depends(require_admin)):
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


@router.delete("/candidates/{candidate_id}")
def delete_candidate(candidate_id: str, admin_user: dict = Depends(require_admin)):
    """Permanently delete a non-admin candidate and all child records in a safe transaction."""
    try:
        parsed_uuid = str(uuid.UUID(candidate_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid candidate ID.") from exc

    if parsed_uuid == str(admin_user.get("id")):
        raise HTTPException(status_code=403, detail="Administrator accounts cannot be deleted.")

    upload_root = (Path(__file__).resolve().parents[2] / "uploads").resolve()
    file_paths: list[str] = []

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id::text AS id, email, role FROM public.users WHERE id = %s::uuid",
                (parsed_uuid,),
            )
            target = cur.fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="Candidate not found.")

            if target.get("role") == "admin" or (target.get("email") or "").strip().lower() == "admin@resume.com":
                raise HTTPException(status_code=403, detail="Administrator accounts cannot be deleted.")

            cur.execute(
                "SELECT file_path FROM public.resumes WHERE candidate_id = %s::uuid AND COALESCE(file_path, '') <> ''",
                (parsed_uuid,),
            )
            file_paths = [row["file_path"] for row in cur.fetchall() if row.get("file_path")]

            for tbl in ("skills", "education", "experience", "projects", "certifications", "resumes"):
                cur.execute(f"DELETE FROM public.{tbl} WHERE candidate_id = %s::uuid", (parsed_uuid,))

            cur.execute("DELETE FROM public.profiles WHERE id = %s::uuid", (parsed_uuid,))
            cur.execute("DELETE FROM public.users WHERE id = %s::uuid AND role = 'candidate'", (parsed_uuid,))
        conn.commit()

    for raw_path in file_paths:
        try:
            candidate_file = Path(raw_path).resolve()
            if candidate_file.is_file() and upload_root in candidate_file.parents:
                candidate_file.unlink()
        except OSError:
            pass

    remove_cached_report(parsed_uuid)
    return {"status": "ok", "message": "Candidate deleted successfully", "candidate_id": parsed_uuid}


@router.get("/resumes")
def list_resumes(admin_user: dict = Depends(require_admin)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT r.id::text AS id, r.candidate_id::text AS candidate_id,
                       u.full_name AS candidate_name, u.email AS candidate_email,
                       r.file_name, r.file_type, r.upload_status, r.error_message,
                       r.created_at, r.parsed_at
                FROM public.resumes r
                LEFT JOIN public.users u ON u.id = r.candidate_id
                ORDER BY r.created_at DESC
                """
            )
            resumes = cur.fetchall()
    return {"admin_id": admin_user["id"], "resumes": resumes}


@router.get("/analytics")
def admin_analytics(_admin_user: dict = Depends(require_admin)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_users,
                    COUNT(*) FILTER (WHERE role = 'candidate') AS total_candidates,
                    COUNT(*) FILTER (WHERE role = 'admin') AS total_admins
                FROM public.users
                """
            )
            users = cur.fetchone() or {}

            cur.execute(
                """
                SELECT
                    COUNT(*) FILTER (
                        WHERE profile_completion > 10
                           OR COALESCE(phone, '') <> ''
                           OR COALESCE(location, '') <> ''
                           OR COALESCE(summary, '') <> ''
                    ) AS profiles_created,
                    COUNT(*) FILTER (WHERE profile_completion >= 80) AS completed_profiles,
                    COUNT(*) FILTER (WHERE profile_completion BETWEEN 20 AND 79) AS in_progress_profiles,
                    COUNT(*) FILTER (WHERE profile_completion < 20) AS starter_profiles
                FROM public.profiles
                WHERE role = 'candidate'
                """
            )
            profiles = cur.fetchone() or {}

            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_resumes,
                    COUNT(*) FILTER (WHERE upload_status = 'parsed') AS parsed_resumes,
                    COUNT(*) FILTER (WHERE upload_status = 'failed') AS failed_resumes,
                    COUNT(*) FILTER (WHERE upload_status IN ('uploaded', 'processing')) AS pending_resumes
                FROM public.resumes
                """
            )
            resumes = cur.fetchone() or {}

            cur.execute("SELECT COUNT(*) AS total_skills FROM public.skills")
            skills = cur.fetchone() or {}

    hydrated_all = fetch_all_hydrated_candidates()
    skill_counts: Counter[str] = Counter()
    for cand in hydrated_all:
        for sk in cand.get("skills") or []:
            skill_counts[sk] += 1
    top_skills = [{"skill": name, "count": cnt} for name, cnt in skill_counts.most_common(8)]
    match_summary = get_matching_summary()

    return {
        "metrics": {
            "total_users": users.get("total_users", 0),
            "total_candidates": users.get("total_candidates", 0),
            "total_admins": users.get("total_admins", 0),
            "profiles_created": profiles.get("profiles_created", 0),
            "completed_profiles": profiles.get("completed_profiles", 0),
            "in_progress_profiles": profiles.get("in_progress_profiles", 0),
            "starter_profiles": profiles.get("starter_profiles", 0),
            "total_resumes": resumes.get("total_resumes", 0),
            "parsed_resumes": resumes.get("parsed_resumes", 0),
            "failed_resumes": resumes.get("failed_resumes", 0),
            "pending_resumes": resumes.get("pending_resumes", 0),
            "total_skills": skills.get("total_skills", 0),
            "avg_match_score": match_summary["avg_match_score"],
            "active_job_descriptions": match_summary["active_job_descriptions"],
        },
        "top_skills": top_skills,
        "score_distribution": match_summary["score_distribution"],
    }
