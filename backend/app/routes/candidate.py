from urllib.parse import unquote
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.auth import require_candidate
from app.db import get_db_connection

router = APIRouter(prefix="/api/candidate", tags=["candidate"])


class ProfileUpdate(BaseModel):
    full_name: str = Field(default="", max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    location: str | None = Field(default=None, max_length=120)
    linkedin_url: str | None = Field(default=None, max_length=300)
    github_url: str | None = Field(default=None, max_length=300)
    portfolio_url: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=4000)


class SkillInput(BaseModel):
    skill_name: str = Field(..., min_length=1, max_length=80)
    skill_type: str = Field(default="technical", max_length=40)


class EducationInput(BaseModel):
    degree: str = Field(default="", max_length=150)
    institution: str = Field(default="", max_length=200)
    field_of_study: str | None = Field(default=None, max_length=150)
    graduation_year: int | None = Field(default=None, ge=1950, le=2050)
    grade: str | None = Field(default=None, max_length=50)


class ExperienceInput(BaseModel):
    job_title: str = Field(default="", max_length=150)
    company: str = Field(default="", max_length=150)
    start_date: str | None = Field(default=None, max_length=50)
    end_date: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=4000)


class ProjectInput(BaseModel):
    project_name: str = Field(default="", max_length=150)
    description: str | None = Field(default=None, max_length=4000)
    technologies: str | None = Field(default=None, max_length=400)
    project_url: str | None = Field(default=None, max_length=300)


class CertificationInput(BaseModel):
    certification_name: str = Field(default="", max_length=200)
    issuing_organization: str | None = Field(default=None, max_length=150)
    issue_date: str | None = Field(default=None, max_length=50)
    credential_url: str | None = Field(default=None, max_length=300)


class ApplyParsedResumeInput(BaseModel):
    profile: ProfileUpdate
    skills: list[str] = Field(default_factory=list)
    education: list[EducationInput] = Field(default_factory=list)
    experience: list[ExperienceInput] = Field(default_factory=list)
    projects: list[ProjectInput] = Field(default_factory=list)
    certifications: list[CertificationInput] = Field(default_factory=list)


def _clean_opt(val: str | None) -> str | None:
    if val is None:
        return None
    stripped = val.strip()
    return stripped or None


def recalculate_completion(cur, candidate_id: str, touch_updated_at: bool = True) -> int:
    """Compute profile completion percentage strictly from saved DB fields."""
    cur.execute(
        """
        SELECT full_name, phone, location, summary, linkedin_url, github_url, portfolio_url
        FROM public.profiles
        WHERE id = %s::uuid
        """,
        (candidate_id,),
    )
    prof = cur.fetchone() or {}
    score = 0
    if (prof.get("full_name") or "").strip():
        score += 10
    if (prof.get("phone") or "").strip():
        score += 10
    if (prof.get("location") or "").strip():
        score += 10
    if (prof.get("summary") or "").strip():
        score += 15
    if any((prof.get(k) or "").strip() for k in ("linkedin_url", "github_url", "portfolio_url")):
        score += 10

    cur.execute("SELECT COUNT(*) AS cnt FROM public.skills WHERE candidate_id = %s::uuid", (candidate_id,))
    if (cur.fetchone() or {}).get("cnt", 0) > 0:
        score += 15

    cur.execute("SELECT COUNT(*) AS cnt FROM public.education WHERE candidate_id = %s::uuid", (candidate_id,))
    if (cur.fetchone() or {}).get("cnt", 0) > 0:
        score += 15

    cur.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM public.experience WHERE candidate_id = %s::uuid) +
          (SELECT COUNT(*) FROM public.projects WHERE candidate_id = %s::uuid) +
          (SELECT COUNT(*) FROM public.certifications WHERE candidate_id = %s::uuid) AS cnt
        """,
        (candidate_id, candidate_id, candidate_id),
    )
    if (cur.fetchone() or {}).get("cnt", 0) > 0:
        score += 15

    if touch_updated_at:
        cur.execute(
            "UPDATE public.profiles SET profile_completion = %s, updated_at = now() WHERE id = %s::uuid",
            (score, candidate_id),
        )
    else:
        cur.execute(
            "UPDATE public.profiles SET profile_completion = %s WHERE id = %s::uuid AND profile_completion IS DISTINCT FROM %s",
            (score, candidate_id, score),
        )
    return score


def _fetch_full_profile(cur, candidate_id: str) -> dict:
    cur.execute(
        """
        SELECT id::text AS id, full_name, email, phone, role, location, summary,
               linkedin_url, github_url, portfolio_url, profile_completion,
               created_at, updated_at
        FROM public.profiles
        WHERE id = %s::uuid
        """,
        (candidate_id,),
    )
    profile = cur.fetchone()
    cur.execute(
        "SELECT id::text AS id, skill_name, skill_type FROM public.skills WHERE candidate_id = %s::uuid ORDER BY skill_name",
        (candidate_id,),
    )
    skills = cur.fetchall()
    cur.execute(
        "SELECT id::text AS id, degree, institution, field_of_study, graduation_year, grade FROM public.education WHERE candidate_id = %s::uuid ORDER BY graduation_year DESC NULLS LAST, id",
        (candidate_id,),
    )
    education = cur.fetchall()
    cur.execute(
        "SELECT id::text AS id, job_title, company, start_date, end_date, description FROM public.experience WHERE candidate_id = %s::uuid ORDER BY id DESC",
        (candidate_id,),
    )
    experience = cur.fetchall()
    cur.execute(
        "SELECT id::text AS id, project_name, description, technologies, project_url FROM public.projects WHERE candidate_id = %s::uuid ORDER BY id DESC",
        (candidate_id,),
    )
    projects = cur.fetchall()
    cur.execute(
        "SELECT id::text AS id, certification_name, issuing_organization, issue_date, credential_url FROM public.certifications WHERE candidate_id = %s::uuid ORDER BY id DESC",
        (candidate_id,),
    )
    certifications = cur.fetchall()
    cur.execute(
        """
        SELECT id::text AS id, file_name, file_type, upload_status, parsed_data, created_at, parsed_at
        FROM public.resumes
        WHERE candidate_id = %s::uuid
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (candidate_id,),
    )
    latest_resume = cur.fetchone()
    return {
        "profile": profile,
        "skills": skills,
        "education": education,
        "experience": experience,
        "projects": projects,
        "certifications": certifications,
        "latest_resume": latest_resume,
    }


@router.get("/dashboard")
def get_dashboard(candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            recalculate_completion(cur, cid, touch_updated_at=False)
            conn.commit()
            data = _fetch_full_profile(cur, cid)
            cur.execute(
                """
                SELECT id::text AS id, file_name, file_type, upload_status, created_at, parsed_at
                FROM public.resumes
                WHERE candidate_id = %s::uuid
                ORDER BY created_at DESC
                LIMIT 5
                """,
                (cid,),
            )
            recent_resumes = cur.fetchall()

    activity = []
    for res in recent_resumes:
        activity.append({
            "type": "resume",
            "title": f"Resume {res['upload_status']}: {res['file_name']}",
            "timestamp": res.get("parsed_at") or res["created_at"],
        })

    prof = data["profile"] or {}
    if (
        prof.get("updated_at")
        and prof.get("created_at")
        and (prof["updated_at"] - prof["created_at"]).total_seconds() > 2
        and prof.get("profile_completion", 0) > 10
    ):
        activity.append({
            "type": "profile",
            "title": f"Profile updated ({prof['profile_completion']}% complete)",
            "timestamp": prof["updated_at"],
        })
    activity.sort(key=lambda x: x["timestamp"], reverse=True)

    return {
        "profile": prof,
        "latest_resume": data["latest_resume"],
        "counts": {
            "skills": len(data["skills"]),
            "education": len(data["education"]),
            "experience": len(data["experience"]),
            "projects": len(data["projects"]),
            "certifications": len(data["certifications"]),
            "resumes": len(recent_resumes),
        },
        "recent_activity": activity[:6],
    }


@router.get("/profile")
def get_full_profile(candidate: dict = Depends(require_candidate)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            recalculate_completion(cur, candidate["id"], touch_updated_at=False)
            conn.commit()
            return _fetch_full_profile(cur, candidate["id"])


@router.get("/resumes")
def list_my_resumes(candidate: dict = Depends(require_candidate)):
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, file_name, file_type, upload_status,
                       parsed_data, error_message, created_at, parsed_at
                FROM public.resumes
                WHERE candidate_id = %s::uuid
                ORDER BY created_at DESC
                """,
                (candidate["id"],),
            )
            resumes = cur.fetchall()
    return {"resumes": resumes}


@router.put("/profile")
def update_profile(body: ProfileUpdate, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    clean_name = body.full_name.strip()
    if len(clean_name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE public.users SET full_name = %s WHERE id = %s::uuid",
                (clean_name, cid),
            )
            cur.execute(
                """
                UPDATE public.profiles
                SET full_name = %s,
                    phone = %s,
                    location = %s,
                    linkedin_url = %s,
                    github_url = %s,
                    portfolio_url = %s,
                    summary = %s,
                    updated_at = now()
                WHERE id = %s::uuid
                """,
                (
                    clean_name,
                    _clean_opt(body.phone),
                    _clean_opt(body.location),
                    _clean_opt(body.linkedin_url),
                    _clean_opt(body.github_url),
                    _clean_opt(body.portfolio_url),
                    _clean_opt(body.summary),
                    cid,
                ),
            )
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.post("/profile/apply-parsed")
def apply_parsed_resume(body: ApplyParsedResumeInput, candidate: dict = Depends(require_candidate)):
    """Save reviewed and edited extracted resume data into the candidate's database profile."""
    cid = candidate["id"]
    clean_name = body.profile.full_name.strip() or candidate.get("full_name") or ""

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if clean_name:
                cur.execute("UPDATE public.users SET full_name = %s WHERE id = %s::uuid", (clean_name, cid))
            cur.execute(
                """
                UPDATE public.profiles
                SET full_name = CASE WHEN %s <> '' THEN %s ELSE full_name END,
                    phone = COALESCE(%s, phone),
                    location = COALESCE(%s, location),
                    linkedin_url = COALESCE(%s, linkedin_url),
                    github_url = COALESCE(%s, github_url),
                    portfolio_url = COALESCE(%s, portfolio_url),
                    summary = COALESCE(%s, summary),
                    updated_at = now()
                WHERE id = %s::uuid
                """,
                (
                    clean_name,
                    clean_name,
                    _clean_opt(body.profile.phone),
                    _clean_opt(body.profile.location),
                    _clean_opt(body.profile.linkedin_url),
                    _clean_opt(body.profile.github_url),
                    _clean_opt(body.profile.portfolio_url),
                    _clean_opt(body.profile.summary),
                    cid,
                ),
            )

            for raw_skill in body.skills:
                skill = raw_skill.strip()
                if skill:
                    cur.execute(
                        """
                        INSERT INTO public.skills (candidate_id, skill_name, skill_type)
                        VALUES (%s::uuid, %s, 'technical')
                        ON CONFLICT (candidate_id, skill_name) DO NOTHING
                        """,
                        (cid, skill),
                    )

            for edu in body.education:
                if edu.degree.strip() or edu.institution.strip():
                    cur.execute(
                        """
                        INSERT INTO public.education (candidate_id, degree, institution, field_of_study, graduation_year, grade)
                        VALUES (%s::uuid, %s, %s, %s, %s, %s)
                        """,
                        (cid, edu.degree.strip(), edu.institution.strip(), _clean_opt(edu.field_of_study), edu.graduation_year, _clean_opt(edu.grade)),
                    )

            for exp in body.experience:
                if exp.job_title.strip() or exp.company.strip() or (exp.description or "").strip():
                    cur.execute(
                        """
                        INSERT INTO public.experience (candidate_id, job_title, company, start_date, end_date, description)
                        VALUES (%s::uuid, %s, %s, %s, %s, %s)
                        """,
                        (cid, exp.job_title.strip(), exp.company.strip(), _clean_opt(exp.start_date), _clean_opt(exp.end_date), _clean_opt(exp.description)),
                    )

            for proj in body.projects:
                if proj.project_name.strip() or (proj.description or "").strip():
                    cur.execute(
                        """
                        INSERT INTO public.projects (candidate_id, project_name, description, technologies, project_url)
                        VALUES (%s::uuid, %s, %s, %s, %s)
                        """,
                        (cid, proj.project_name.strip(), _clean_opt(proj.description), _clean_opt(proj.technologies), _clean_opt(proj.project_url)),
                    )

            for cert in body.certifications:
                if cert.certification_name.strip():
                    cur.execute(
                        """
                        INSERT INTO public.certifications (candidate_id, certification_name, issuing_organization, issue_date, credential_url)
                        VALUES (%s::uuid, %s, %s, %s, %s)
                        """,
                        (cid, cert.certification_name.strip(), _clean_opt(cert.issuing_organization), _clean_opt(cert.issue_date), _clean_opt(cert.credential_url)),
                    )

            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.post("/skills")
def add_skill(body: SkillInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    name = body.skill_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Skill name cannot be empty.")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.skills (candidate_id, skill_name, skill_type)
                VALUES (%s::uuid, %s, %s)
                ON CONFLICT (candidate_id, skill_name) DO NOTHING
                """,
                (cid, name, body.skill_type.strip() or "technical"),
            )
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/skills/{skill_id}")
def delete_skill(skill_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.skills WHERE id = %s::uuid AND candidate_id = %s::uuid", (skill_id, cid))
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.post("/education")
def add_education(body: EducationInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    if not body.degree.strip() and not body.institution.strip():
        raise HTTPException(status_code=400, detail="Degree or institution is required.")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.education (candidate_id, degree, institution, field_of_study, graduation_year, grade)
                VALUES (%s::uuid, %s, %s, %s, %s, %s)
                """,
                (cid, body.degree.strip(), body.institution.strip(), _clean_opt(body.field_of_study), body.graduation_year, _clean_opt(body.grade)),
            )
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.put("/education/{item_id}")
def update_education(item_id: str, body: EducationInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.education
                SET degree = %s, institution = %s, field_of_study = %s, graduation_year = %s, grade = %s
                WHERE id = %s::uuid AND candidate_id = %s::uuid
                """,
                (body.degree.strip(), body.institution.strip(), _clean_opt(body.field_of_study), body.graduation_year, _clean_opt(body.grade), item_id, cid),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Education record not found.")
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/education/{item_id}")
def delete_education(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.education WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.post("/experience")
def add_experience(body: ExperienceInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    if not body.job_title.strip() and not body.company.strip():
        raise HTTPException(status_code=400, detail="Job title or company is required.")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.experience (candidate_id, job_title, company, start_date, end_date, description)
                VALUES (%s::uuid, %s, %s, %s, %s, %s)
                """,
                (cid, body.job_title.strip(), body.company.strip(), _clean_opt(body.start_date), _clean_opt(body.end_date), _clean_opt(body.description)),
            )
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.put("/experience/{item_id}")
def update_experience(item_id: str, body: ExperienceInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.experience
                SET job_title = %s, company = %s, start_date = %s, end_date = %s, description = %s
                WHERE id = %s::uuid AND candidate_id = %s::uuid
                """,
                (body.job_title.strip(), body.company.strip(), _clean_opt(body.start_date), _clean_opt(body.end_date), _clean_opt(body.description), item_id, cid),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Experience record not found.")
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/experience/{item_id}")
def delete_experience(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.experience WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.post("/projects")
def add_project(body: ProjectInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    if not body.project_name.strip():
        raise HTTPException(status_code=400, detail="Project name is required.")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.projects (candidate_id, project_name, description, technologies, project_url)
                VALUES (%s::uuid, %s, %s, %s, %s)
                """,
                (cid, body.project_name.strip(), _clean_opt(body.description), _clean_opt(body.technologies), _clean_opt(body.project_url)),
            )
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.put("/projects/{item_id}")
def update_project(item_id: str, body: ProjectInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.projects
                SET project_name = %s, description = %s, technologies = %s, project_url = %s
                WHERE id = %s::uuid AND candidate_id = %s::uuid
                """,
                (body.project_name.strip(), _clean_opt(body.description), _clean_opt(body.technologies), _clean_opt(body.project_url), item_id, cid),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Project record not found.")
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/projects/{item_id}")
def delete_project(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.projects WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.post("/certifications")
def add_certification(body: CertificationInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    if not body.certification_name.strip():
        raise HTTPException(status_code=400, detail="Certification name is required.")
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.certifications (candidate_id, certification_name, issuing_organization, issue_date, credential_url)
                VALUES (%s::uuid, %s, %s, %s, %s)
                """,
                (cid, body.certification_name.strip(), _clean_opt(body.issuing_organization), _clean_opt(body.issue_date), _clean_opt(body.credential_url)),
            )
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.put("/certifications/{item_id}")
def update_certification(item_id: str, body: CertificationInput, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.certifications
                SET certification_name = %s, issuing_organization = %s, issue_date = %s, credential_url = %s
                WHERE id = %s::uuid AND candidate_id = %s::uuid
                """,
                (body.certification_name.strip(), _clean_opt(body.issuing_organization), _clean_opt(body.issue_date), _clean_opt(body.credential_url), item_id, cid),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="Certification record not found.")
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/certifications/{item_id}")
def delete_certification(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.certifications WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            conn.commit()
            return _fetch_full_profile(cur, cid)


_BENCHMARK_ROLES = [
    {
        "job_role": "Data Scientist",
        "required_skills": ["Python", "SQL", "Machine Learning", "AWS", "TensorFlow", "Docker", "Scikit-learn", "Pandas"],
        "preferred_skills": ["PyTorch", "FastAPI", "Kubernetes"],
        "min_experience_years": 2,
        "education_requirements": ["Bachelor's"],
        "raw_text": "Data Scientist role requiring Python, SQL, Machine Learning, TensorFlow, AWS, Docker, Scikit-learn, and Pandas.",
    },
    {
        "job_role": "Senior ML & Backend Engineer",
        "required_skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "Kubernetes", "AWS", "Machine Learning", "REST API"],
        "preferred_skills": ["Redis", "Apache Kafka", "CI/CD"],
        "min_experience_years": 3,
        "education_requirements": ["Bachelor's"],
        "raw_text": "Senior ML and Backend Engineer building FastAPI microservices, PostgreSQL data stores, Docker/Kubernetes on AWS.",
    },
    {
        "job_role": "Full-Stack Software Engineer",
        "required_skills": ["JavaScript", "TypeScript", "React", "Python", "FastAPI", "PostgreSQL", "Git", "AWS"],
        "preferred_skills": ["Docker", "CI/CD", "HTML", "CSS"],
        "min_experience_years": 2,
        "education_requirements": ["Bachelor's"],
        "raw_text": "Full-Stack Software Engineer working across React, TypeScript, JavaScript, Python FastAPI, PostgreSQL, and AWS.",
    },
]


@router.get("/recommendations")
def candidate_personal_recommendations(candidate: dict = Depends(require_candidate)):
    """Evaluate ONLY the authenticated candidate's own profile for personal job readiness & skill gap insights."""
    from app.candidate_data import fetch_hydrated_candidate_detail
    from matching.evaluate import evaluate_candidate

    cid = candidate["id"]
    hydrated = fetch_hydrated_candidate_detail(cid)
    if not hydrated:
        raise HTTPException(status_code=404, detail="Candidate profile not found.")

    p = hydrated["profile"]
    scoring_cand = {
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
    }

    recommended_jobs = []
    for job in _BENCHMARK_ROLES:
        ev = evaluate_candidate(scoring_cand, job)
        recommended_jobs.append({
            "job_role": job["job_role"],
            "match_score": ev["matching_score"],
            "skill_score": ev["skill_score"],
            "semantic_score": ev["semantic_score"],
            "match_tier": ev["match_tier"],
            "matched_skills": ev["Matched Skills"],
            "missing_skills": ev["Missing Skills"],
            "recommendations": ev["Recommendations"],
        })

    recommended_jobs.sort(key=lambda r: r["match_score"], reverse=True)
    top_role = recommended_jobs[0] if recommended_jobs else None

    return {
        "target_role": top_role["job_role"] if top_role else "Software & AI Engineer",
        "extracted_profile": {
            "skills": [s["skill_name"] for s in hydrated["skills"]],
            "experience": hydrated["experience"],
            "education": hydrated["education"],
            "projects": hydrated["projects"],
            "experience_years": hydrated.get("experience_years", 0),
            "resume_status": (hydrated.get("resume_history") or [{}])[0].get("upload_status", "not_uploaded"),
        },
        "recommended_jobs": recommended_jobs,
    }


_ATS_LABELS = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "zoho": "Zoho Recruit",
    "workday": "Workday",
    "direct": "Direct",
}


def _format_ats_source(raw: str | None) -> str:
    clean = (raw or "").strip().lower()
    return _ATS_LABELS.get(clean, clean.title() if clean else "Direct")


def _normalize_outcome(ats_status: str | None, recommendation: str | None, score: float | None) -> str:
    st = (ats_status or "").strip()
    rec = (recommendation or "").strip()
    st_low = st.lower()
    if "selected" in st_low or "passed" in st_low or rec in {"Strong Hire", "Hire"} or (score is not None and score >= 70.0):
        return "Selected / Interview Passed - Next Round"
    if "hold" in st_low or "reject" in st_low or rec == "Hold" or (score is not None and score < 70.0):
        return "Hold / Rejected - Skill Review"
    return "In Review"


@router.get("/applications")
def get_candidate_applications(candidate: dict = Depends(require_candidate)):
    """Return pipeline applications & real-time stages/outcomes strictly for the signed-in candidate."""
    from app.m4_store import ensure_milestone4_tables
    from interview.db_store import ensure_milestone3_tables

    ensure_milestone3_tables()
    ensure_milestone4_tables()

    cid = str(candidate["id"])
    cemail = (candidate.get("email") or "").strip().lower()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT file_name, upload_status, parsed_data, created_at, parsed_at
                FROM public.resumes
                WHERE candidate_id = %s::uuid
                ORDER BY created_at DESC
                LIMIT 5
                """,
                (cid,),
            )
            resumes = cur.fetchall()

            cur.execute(
                """
                SELECT id::text AS id, job_role, voice_score::float AS voice_score,
                       final_score::float AS final_score, created_at
                FROM public.voice_screenings
                WHERE candidate_id = %s::uuid
                   OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s)
                ORDER BY created_at DESC
                """,
                (cid, cemail, cemail),
            )
            voice_rows = cur.fetchall()

            cur.execute(
                """
                SELECT id::text AS id, job_role, status, ats_provider, created_at, completed_at
                FROM public.interview_sessions
                WHERE candidate_id = %s::uuid
                   OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s)
                ORDER BY created_at DESC
                """,
                (cid, cemail, cemail),
            )
            session_rows = cur.fetchall()

            cur.execute(
                """
                SELECT id::text AS id, job_role, overall_score::float AS overall_score,
                       recommendation, ats_provider, ats_status, created_at
                FROM public.interview_reports
                WHERE candidate_id = %s::uuid
                   OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s)
                ORDER BY created_at DESC
                """,
                (cid, cemail, cemail),
            )
            report_rows = cur.fetchall()

            ats_logs = []
            if cemail:
                cur.execute(
                    """
                    SELECT provider, action, status_pushed, details, created_at
                    FROM public.ats_sync_logs
                    WHERE LOWER(candidate_email) = %s
                    ORDER BY created_at DESC
                    """,
                    (cemail,),
                )
                ats_logs = cur.fetchall()

    latest_resume = resumes[0] if resumes else None
    has_parsed_resume = any((r.get("upload_status") == "parsed") for r in resumes)
    resume_ts = (latest_resume.get("parsed_at") or latest_resume.get("created_at")) if latest_resume else None

    apps_by_role: dict[str, dict] = {}

    def _ensure_role_entry(raw_role: str | None, source: str = "Direct") -> dict:
        role_label = (raw_role or "").strip() or "General Software & AI Track"
        key = role_label.lower()
        if key not in apps_by_role:
            apps_by_role[key] = {
                "application_id": role_label,
                "role_title": role_label,
                "source_ats": source,
                "current_stage": "Resume Parsed" if has_parsed_resume else "Applied",
                "final_outcome": "In Review",
                "last_updated": resume_ts or candidate.get("created_at"),
                "_rank": 2 if has_parsed_resume else 1,
            }
        return apps_by_role[key]

    def _touch(entry: dict, ts) -> None:
        if ts and (entry["last_updated"] is None or str(ts) > str(entry["last_updated"])):
            entry["last_updated"] = ts

    for log in ats_logs:
        details = log.get("details") if isinstance(log.get("details"), dict) else {}
        role_hint = details.get("role") or (report_rows[0]["job_role"] if report_rows else None) or "Candidate Pipeline"
        src = _format_ats_source(log.get("provider"))
        entry = _ensure_role_entry(role_hint, src)
        if src != "Direct":
            entry["source_ats"] = src
        if log.get("action") == "Post-Interview Status Update" and entry["_rank"] < 5:
            entry["current_stage"] = "Final Decision"
            entry["_rank"] = 5
            entry["final_outcome"] = _normalize_outcome(log.get("status_pushed"), None, None)
        _touch(entry, log.get("created_at"))

    for vr in voice_rows:
        entry = _ensure_role_entry(vr.get("job_role"))
        if entry["_rank"] < 3:
            entry["current_stage"] = "Voice Screening"
            entry["_rank"] = 3
        _touch(entry, vr.get("created_at"))

    for sr in session_rows:
        src = _format_ats_source(sr.get("ats_provider")) if sr.get("ats_provider") else "Direct"
        entry = _ensure_role_entry(sr.get("job_role"), src)
        if src != "Direct" and entry["source_ats"] == "Direct":
            entry["source_ats"] = src
        if entry["_rank"] < 4:
            entry["current_stage"] = "AI Interview"
            entry["_rank"] = 4
        _touch(entry, sr.get("completed_at") or sr.get("created_at"))

    for rep in report_rows:
        src = _format_ats_source(rep.get("ats_provider")) if rep.get("ats_provider") else "Direct"
        entry = _ensure_role_entry(rep.get("job_role"), src)
        if src != "Direct":
            entry["source_ats"] = src
        entry["current_stage"] = "Final Decision"
        entry["_rank"] = 5
        entry["final_outcome"] = _normalize_outcome(
            rep.get("ats_status"),
            rep.get("recommendation"),
            rep.get("overall_score"),
        )
        _touch(entry, rep.get("created_at"))

    if not apps_by_role:
        _ensure_role_entry("General Candidate Profile", "Direct")

    applications = sorted(
        (
            {k: v for k, v in item.items() if k != "_rank"}
            for item in apps_by_role.values()
        ),
        key=lambda row: str(row.get("last_updated") or ""),
        reverse=True,
    )

    return {
        "candidate_email": candidate.get("email"),
        "applications": applications,
    }


@router.delete("/applications/{application_id:path}")
def delete_candidate_application(
    application_id: str,
    candidate: dict = Depends(require_candidate),
):
    """Withdraw/delete a single role application belonging strictly to the signed-in candidate."""
    from app.m4_store import ensure_milestone4_tables
    from interview.db_store import ensure_milestone3_tables

    ensure_milestone3_tables()
    ensure_milestone4_tables()

    target_role = unquote(application_id or "").strip()
    if not target_role:
        raise HTTPException(status_code=400, detail="Application role identifier is required.")

    role_key = target_role.lower()
    cid = str(candidate["id"])
    cemail = (candidate.get("email") or "").strip().lower()
    deleted_counts: dict[str, int] = {}

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM public.interview_reports
                WHERE (candidate_id = %s::uuid OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s))
                  AND LOWER(COALESCE(job_role, '')) = %s
                """,
                (cid, cemail, cemail, role_key),
            )
            deleted_counts["interview_reports"] = cur.rowcount or 0

            cur.execute(
                """
                DELETE FROM public.interview_sessions
                WHERE (candidate_id = %s::uuid OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s))
                  AND LOWER(COALESCE(job_role, '')) = %s
                """,
                (cid, cemail, cemail, role_key),
            )
            deleted_counts["interview_sessions"] = cur.rowcount or 0

            cur.execute(
                """
                DELETE FROM public.voice_screenings
                WHERE (candidate_id = %s::uuid OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s))
                  AND LOWER(COALESCE(job_role, '')) = %s
                """,
                (cid, cemail, cemail, role_key),
            )
            deleted_counts["voice_screenings"] = cur.rowcount or 0

            if cemail:
                cur.execute(
                    """
                    DELETE FROM public.ats_sync_logs
                    WHERE LOWER(candidate_email) = %s
                      AND LOWER(COALESCE(details->>'role', '')) = %s
                    """,
                    (cemail, role_key),
                )
                deleted_counts["ats_sync_logs"] = cur.rowcount or 0
            else:
                deleted_counts["ats_sync_logs"] = 0

        conn.commit()

    total_deleted = sum(deleted_counts.values())
    if total_deleted == 0:
        raise HTTPException(status_code=404, detail=f"Application for '{target_role}' was not found.")

    return {
        "status": "ok",
        "deleted_role": target_role,
        "deleted_counts": deleted_counts,
        "message": f"Removed your application for {target_role}.",
    }
