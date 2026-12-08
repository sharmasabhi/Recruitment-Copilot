"""Shared candidate profile + parsed-resume hydration helpers for Admin and Matching routes."""

from __future__ import annotations

from typing import Any

from app.db import get_db_connection
from app.parser.extract import parse_text
from matching.evaluate import _estimate_experience_years
from matching.normalizer import extract_skills_from_text, normalize_skills


def _profile_status_label(completion: int | None) -> str:
    val = completion or 0
    if val >= 80:
        return "Completed"
    if val > 10:
        return "In Progress"
    return "Pending"


def _merge_resume_into_candidate(
    profile: dict[str, Any],
    skills: list[dict[str, Any]],
    education: list[dict[str, Any]],
    experience: list[dict[str, Any]],
    projects: list[dict[str, Any]],
    certifications: list[dict[str, Any]],
    resumes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Fill missing profile/section fields from the latest parsed resume without hiding DB edits."""
    latest_parsed = next(
        (r for r in resumes if r.get("upload_status") == "parsed" and (r.get("extracted_text") or r.get("parsed_data"))),
        None,
    )

    reparsed: dict[str, Any] = {}
    extracted_text = ""
    if latest_parsed:
        extracted_text = (latest_parsed.get("extracted_text") or "").strip()
        stored_parsed = latest_parsed.get("parsed_data") if isinstance(latest_parsed.get("parsed_data"), dict) else {}
        if extracted_text:
            reparsed = parse_text(extracted_text)
        else:
            reparsed = stored_parsed

    # Fill scalar profile fields if blank in DB.
    hydrated_profile = dict(profile)
    for field in ("phone", "location", "summary", "linkedin_url", "github_url", "portfolio_url"):
        if not (hydrated_profile.get(field) or "").strip():
            val = reparsed.get(field)
            if isinstance(val, str) and val.strip():
                hydrated_profile[field] = val.strip()

    # Merge skills from DB + reparsed resume + extracted text (normalized via synonym dictionary).
    db_skill_names = [s.get("skill_name") if isinstance(s, dict) else str(s) for s in skills]
    resume_skills = list(reparsed.get("skills") or [])
    text_skills = extract_skills_from_text(extracted_text) if extracted_text else []
    merged_skill_names = normalize_skills(db_skill_names + resume_skills + text_skills)

    if skills:
        existing_lower = {str(s.get("skill_name", "")).lower(): s for s in skills if isinstance(s, dict)}
        hydrated_skills = []
        for name in merged_skill_names:
            hydrated_skills.append(existing_lower.get(name.lower()) or {"id": None, "skill_name": name, "skill_type": "technical"})
    else:
        hydrated_skills = [{"id": None, "skill_name": name, "skill_type": "technical"} for name in merged_skill_names]

    hydrated_education = education if education else list(reparsed.get("education_items") or [])
    hydrated_experience = experience if experience else list(reparsed.get("experience_items") or [])
    hydrated_projects = projects if projects else list(reparsed.get("projects_items") or [])
    hydrated_certifications = certifications if certifications else list(reparsed.get("certifications_items") or [])

    # Strip internal heavy fields from resume_history list returned to UI while preserving resume_text for matching.
    resume_history = [
        {
            "id": r.get("id"),
            "file_name": r.get("file_name"),
            "file_type": r.get("file_type"),
            "upload_status": r.get("upload_status"),
            "error_message": r.get("error_message"),
            "created_at": r.get("created_at"),
            "parsed_at": r.get("parsed_at"),
        }
        for r in resumes
    ]

    candidate_for_scoring = {
        "id": hydrated_profile.get("id"),
        "full_name": hydrated_profile.get("full_name"),
        "email": hydrated_profile.get("email"),
        "summary": hydrated_profile.get("summary"),
        "skills": [s["skill_name"] for s in hydrated_skills],
        "education": hydrated_education,
        "experience": hydrated_experience,
        "projects": hydrated_projects,
        "certifications": hydrated_certifications,
        "resume_text": extracted_text,
    }
    exp_years = _estimate_experience_years(candidate_for_scoring)

    return {
        "profile": hydrated_profile,
        "skills": hydrated_skills,
        "education": hydrated_education,
        "experience": hydrated_experience,
        "work_experience": hydrated_experience,
        "projects": hydrated_projects,
        "certifications": hydrated_certifications,
        "resumes": resume_history,
        "resume_history": resume_history,
        "resume_text": extracted_text,
        "experience_years": exp_years,
    }


def fetch_hydrated_candidate_detail(candidate_id: str) -> dict[str, Any] | None:
    """Fetch a single candidate from PostgreSQL in one query and hydrate missing fields from parsed resumes."""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        u.id::text AS id,
                        COALESCE(NULLIF(p.full_name, ''), u.full_name) AS full_name,
                        u.email,
                        u.role,
                        u.created_at,
                        p.phone,
                        p.location,
                        p.summary,
                        p.linkedin_url,
                        p.github_url,
                        p.portfolio_url,
                        COALESCE(p.profile_completion, 0) AS profile_completion,
                        p.updated_at,
                        COALESCE((
                            SELECT json_agg(json_build_object('id', s.id::text, 'skill_name', s.skill_name, 'skill_type', s.skill_type) ORDER BY s.skill_name)
                            FROM public.skills s WHERE s.candidate_id = u.id
                        ), '[]'::json) AS skills,
                        COALESCE((
                            SELECT json_agg(json_build_object('id', ed.id::text, 'degree', ed.degree, 'institution', ed.institution, 'field_of_study', ed.field_of_study, 'graduation_year', ed.graduation_year, 'grade', ed.grade) ORDER BY ed.graduation_year DESC NULLS LAST, ed.id)
                            FROM public.education ed WHERE ed.candidate_id = u.id
                        ), '[]'::json) AS education,
                        COALESCE((
                            SELECT json_agg(json_build_object('id', ex.id::text, 'job_title', ex.job_title, 'company', ex.company, 'start_date', ex.start_date, 'end_date', ex.end_date, 'description', ex.description) ORDER BY ex.id DESC)
                            FROM public.experience ex WHERE ex.candidate_id = u.id
                        ), '[]'::json) AS experience,
                        COALESCE((
                            SELECT json_agg(json_build_object('id', pr.id::text, 'project_name', pr.project_name, 'description', pr.description, 'technologies', pr.technologies, 'project_url', pr.project_url) ORDER BY pr.id DESC)
                            FROM public.projects pr WHERE pr.candidate_id = u.id
                        ), '[]'::json) AS projects,
                        COALESCE((
                            SELECT json_agg(json_build_object('id', ce.id::text, 'certification_name', ce.certification_name, 'issuing_organization', ce.issuing_organization, 'issue_date', ce.issue_date, 'credential_url', ce.credential_url) ORDER BY ce.id DESC)
                            FROM public.certifications ce WHERE ce.candidate_id = u.id
                        ), '[]'::json) AS certifications,
                        COALESCE((
                            SELECT json_agg(json_build_object(
                                'id', r.id::text,
                                'file_name', r.file_name,
                                'file_type', r.file_type,
                                'upload_status', r.upload_status,
                                'error_message', r.error_message,
                                'created_at', r.created_at,
                                'parsed_at', r.parsed_at,
                                'extracted_text', r.extracted_text,
                                'parsed_data', r.parsed_data
                            ) ORDER BY r.created_at DESC)
                            FROM public.resumes r WHERE r.candidate_id = u.id
                        ), '[]'::json) AS resumes
                    FROM public.users u
                    LEFT JOIN public.profiles p ON p.id = u.id
                    WHERE u.id = %s::uuid AND u.role = 'candidate'
                    """,
                    (candidate_id,),
                )
                row = cur.fetchone()
                if not row:
                    return None
    except Exception:
        return None

    profile = {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "created_at": row["created_at"],
        "phone": row.get("phone"),
        "location": row.get("location"),
        "summary": row.get("summary"),
        "linkedin_url": row.get("linkedin_url"),
        "github_url": row.get("github_url"),
        "portfolio_url": row.get("portfolio_url"),
        "profile_completion": row.get("profile_completion", 0),
        "profile_status": _profile_status_label(row.get("profile_completion")),
        "updated_at": row.get("updated_at"),
    }

    return _merge_resume_into_candidate(
        profile=profile,
        skills=list(row.get("skills") or []),
        education=list(row.get("education") or []),
        experience=list(row.get("experience") or []),
        projects=list(row.get("projects") or []),
        certifications=list(row.get("certifications") or []),
        resumes=list(row.get("resumes") or []),
    )


def fetch_all_hydrated_candidates() -> list[dict[str, Any]]:
    """Load all registered candidates and hydrate missing fields from parsed resumes in a single DB query."""
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    u.id::text AS id,
                    COALESCE(NULLIF(p.full_name, ''), u.full_name) AS full_name,
                    u.email,
                    u.role,
                    u.created_at,
                    p.phone,
                    p.location,
                    p.summary,
                    p.linkedin_url,
                    p.github_url,
                    p.portfolio_url,
                    COALESCE(p.profile_completion, 0) AS profile_completion,
                    p.updated_at,
                    COALESCE((
                        SELECT json_agg(json_build_object('id', s.id::text, 'skill_name', s.skill_name, 'skill_type', s.skill_type) ORDER BY s.skill_name)
                        FROM public.skills s WHERE s.candidate_id = u.id
                    ), '[]'::json) AS skills,
                    COALESCE((
                        SELECT json_agg(json_build_object('id', ed.id::text, 'degree', ed.degree, 'institution', ed.institution, 'field_of_study', ed.field_of_study, 'graduation_year', ed.graduation_year, 'grade', ed.grade) ORDER BY ed.graduation_year DESC NULLS LAST, ed.id)
                        FROM public.education ed WHERE ed.candidate_id = u.id
                    ), '[]'::json) AS education,
                    COALESCE((
                        SELECT json_agg(json_build_object('id', ex.id::text, 'job_title', ex.job_title, 'company', ex.company, 'start_date', ex.start_date, 'end_date', ex.end_date, 'description', ex.description) ORDER BY ex.id DESC)
                        FROM public.experience ex WHERE ex.candidate_id = u.id
                    ), '[]'::json) AS experience,
                    COALESCE((
                        SELECT json_agg(json_build_object('id', pr.id::text, 'project_name', pr.project_name, 'description', pr.description, 'technologies', pr.technologies, 'project_url', pr.project_url) ORDER BY pr.id DESC)
                        FROM public.projects pr WHERE pr.candidate_id = u.id
                    ), '[]'::json) AS projects,
                    COALESCE((
                        SELECT json_agg(json_build_object('id', ce.id::text, 'certification_name', ce.certification_name, 'issuing_organization', ce.issuing_organization, 'issue_date', ce.issue_date, 'credential_url', ce.credential_url) ORDER BY ce.id DESC)
                        FROM public.certifications ce WHERE ce.candidate_id = u.id
                    ), '[]'::json) AS certifications,
                    COALESCE((
                        SELECT json_agg(json_build_object(
                            'id', r.id::text,
                            'file_name', r.file_name,
                            'file_type', r.file_type,
                            'upload_status', r.upload_status,
                            'error_message', r.error_message,
                            'created_at', r.created_at,
                            'parsed_at', r.parsed_at,
                            'extracted_text', r.extracted_text,
                            'parsed_data', r.parsed_data
                        ) ORDER BY r.created_at DESC)
                        FROM public.resumes r WHERE r.candidate_id = u.id
                    ), '[]'::json) AS resumes
                FROM public.users u
                LEFT JOIN public.profiles p ON p.id = u.id
                WHERE u.role = 'candidate'
                ORDER BY u.created_at DESC
                """
            )
            rows = cur.fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        profile = {
            "id": row["id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "role": row["role"],
            "created_at": row["created_at"],
            "phone": row.get("phone"),
            "location": row.get("location"),
            "summary": row.get("summary"),
            "linkedin_url": row.get("linkedin_url"),
            "github_url": row.get("github_url"),
            "portfolio_url": row.get("portfolio_url"),
            "profile_completion": row.get("profile_completion", 0),
            "profile_status": _profile_status_label(row.get("profile_completion")),
            "updated_at": row.get("updated_at"),
        }
        merged = _merge_resume_into_candidate(
            profile=profile,
            skills=list(row.get("skills") or []),
            education=list(row.get("education") or []),
            experience=list(row.get("experience") or []),
            projects=list(row.get("projects") or []),
            certifications=list(row.get("certifications") or []),
            resumes=list(row.get("resumes") or []),
        )
        p = merged["profile"]
        results.append({
            "id": p["id"],
            "full_name": p["full_name"],
            "email": p["email"],
            "summary": p.get("summary"),
            "skills": [s["skill_name"] for s in merged["skills"]],
            "education": merged["education"],
            "experience": merged["experience"],
            "projects": merged["projects"],
            "certifications": merged["certifications"],
            "resume_text": merged["resume_text"],
            "experience_years": merged["experience_years"],
        })
    return results
