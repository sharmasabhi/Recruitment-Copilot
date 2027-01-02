from urllib.parse import unquote
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from app.auth import require_candidate
from app.db import get_db_connection
from app.m4_store import log_candidate_activity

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
    """Compute profile completion percentage strictly from saved DB fields and parsed resume status."""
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
        score += 5
    if (prof.get("location") or "").strip():
        score += 5
    if (prof.get("summary") or "").strip():
        score += 10
    if any((prof.get(k) or "").strip() for k in ("linkedin_url", "github_url", "portfolio_url")):
        score += 10

    cur.execute("SELECT COUNT(*) AS cnt FROM public.skills WHERE candidate_id = %s::uuid", (candidate_id,))
    skills_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
    if skills_cnt > 0:
        score += 15

    cur.execute("SELECT COUNT(*) AS cnt FROM public.education WHERE candidate_id = %s::uuid", (candidate_id,))
    edu_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
    if edu_cnt > 0:
        score += 15

    cur.execute("SELECT COUNT(*) AS cnt FROM public.experience WHERE candidate_id = %s::uuid", (candidate_id,))
    exp_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
    if exp_cnt > 0:
        score += 15

    cur.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM public.projects WHERE candidate_id = %s::uuid) +
          (SELECT COUNT(*) FROM public.certifications WHERE candidate_id = %s::uuid) AS cnt
        """,
        (candidate_id, candidate_id),
    )
    proj_cert_cnt = int((cur.fetchone() or {}).get("cnt") or 0)
    if proj_cert_cnt > 0:
        score += 5

    cur.execute(
        "SELECT 1 FROM public.resumes WHERE candidate_id = %s::uuid AND upload_status = 'parsed' LIMIT 1",
        (candidate_id,),
    )
    has_parsed_resume = bool(cur.fetchone())
    if has_parsed_resume:
        score += 10

    has_extra_profile = any(
        (prof.get(k) or "").strip()
        for k in ("phone", "location", "summary", "linkedin_url", "github_url", "portfolio_url")
    )
    saved_entries = skills_cnt + edu_cnt + exp_cnt + proj_cert_cnt
    if not has_parsed_resume and saved_entries == 0 and not has_extra_profile:
        score = 0

    score = min(100, score)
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


def sync_parsed_resume_to_profile(
    cur,
    candidate_id: str,
    parsed: dict,
    backfill_only: bool = False,
) -> int:
    """Persist structured fields extracted from a parsed resume into the candidate's DB tables."""
    from app.parser.extract import enrich_structured_profile

    pd = enrich_structured_profile(dict(parsed or {}))
    contact = pd.get("contact") if isinstance(pd.get("contact"), dict) else {}
    links = pd.get("links") if isinstance(pd.get("links"), dict) else {}
    quals = pd.get("qualifications") if isinstance(pd.get("qualifications"), dict) else {}

    cur.execute(
        """
        INSERT INTO public.profiles (id, full_name, email, role)
        SELECT id, full_name, email, role
        FROM public.users
        WHERE id = %s::uuid
        ON CONFLICT (id) DO NOTHING
        """,
        (candidate_id,),
    )

    phone_val = _clean_opt(pd.get("phone") or contact.get("phone"))
    loc_val = _clean_opt(pd.get("location") or contact.get("location"))
    li_val = _clean_opt(pd.get("linkedin_url") or links.get("linkedin"))
    gh_val = _clean_opt(pd.get("github_url") or links.get("github"))
    pf_val = _clean_opt(pd.get("portfolio_url") or links.get("portfolio") or links.get("website"))
    sum_val = _clean_opt(pd.get("summary") or quals.get("summary"))

    cur.execute(
        """
        UPDATE public.profiles
        SET phone = COALESCE(NULLIF(phone, ''), %s),
            location = COALESCE(NULLIF(location, ''), %s),
            linkedin_url = COALESCE(NULLIF(linkedin_url, ''), %s),
            github_url = COALESCE(NULLIF(github_url, ''), %s),
            portfolio_url = COALESCE(NULLIF(portfolio_url, ''), %s),
            summary = COALESCE(NULLIF(summary, ''), %s),
            updated_at = now()
        WHERE id = %s::uuid
        """,
        (
            phone_val[:40] if phone_val else None,
            loc_val[:120] if loc_val else None,
            li_val[:300] if li_val else None,
            gh_val[:300] if gh_val else None,
            pf_val[:300] if pf_val else None,
            sum_val[:4000] if sum_val else None,
            candidate_id,
        ),
    )

    # Skills
    skills_list = [str(s).strip()[:80] for s in (pd.get("skills") or []) if str(s).strip()]
    cur.execute("SELECT skill_name FROM public.skills WHERE candidate_id = %s::uuid", (candidate_id,))
    existing_skills = {str(r["skill_name"]).strip().lower() for r in cur.fetchall() if r.get("skill_name")}
    if skills_list and (not backfill_only or not existing_skills):
        for sk in skills_list:
            if sk.lower() not in existing_skills:
                cur.execute(
                    """
                    INSERT INTO public.skills (candidate_id, skill_name, skill_type)
                    VALUES (%s::uuid, %s, 'technical')
                    ON CONFLICT (candidate_id, skill_name) DO NOTHING
                    """,
                    (candidate_id, sk),
                )
                existing_skills.add(sk.lower())

    # Education
    edu_list = list(pd.get("education_items") or pd.get("education") or [])
    cur.execute("SELECT degree, institution FROM public.education WHERE candidate_id = %s::uuid", (candidate_id,))
    existing_edu = {
        (str(r.get("degree") or "").strip().lower(), str(r.get("institution") or "").strip().lower())
        for r in cur.fetchall()
    }
    if edu_list and (not backfill_only or not existing_edu):
        for edu in edu_list:
            if not isinstance(edu, dict):
                continue
            deg = str(edu.get("degree") or "").strip()[:150]
            inst = str(edu.get("institution") or "").strip()[:200]
            if not deg and not inst:
                continue
            key = (deg.lower(), inst.lower())
            if key not in existing_edu:
                grad_yr = edu.get("graduation_year")
                try:
                    grad_yr = int(grad_yr) if grad_yr is not None else None
                except (TypeError, ValueError):
                    grad_yr = None
                cur.execute(
                    """
                    INSERT INTO public.education (candidate_id, degree, institution, field_of_study, graduation_year, grade)
                    VALUES (%s::uuid, %s, %s, %s, %s, %s)
                    """,
                    (
                        candidate_id,
                        deg,
                        inst,
                        _clean_opt(edu.get("field_of_study"))[:150] if edu.get("field_of_study") else None,
                        grad_yr if grad_yr and 1950 <= grad_yr <= 2050 else None,
                        _clean_opt(edu.get("grade"))[:50] if edu.get("grade") else None,
                    ),
                )
                existing_edu.add(key)

    # Experience
    exp_list = list(pd.get("experience_items") or pd.get("experience") or [])
    cur.execute("SELECT job_title, company FROM public.experience WHERE candidate_id = %s::uuid", (candidate_id,))
    existing_exp = {
        (str(r.get("job_title") or "").strip().lower(), str(r.get("company") or "").strip().lower())
        for r in cur.fetchall()
    }
    if exp_list and (not backfill_only or not existing_exp):
        for exp in exp_list:
            if not isinstance(exp, dict):
                continue
            title = str(exp.get("job_title") or "").strip()[:150]
            comp = str(exp.get("company") or "").strip()[:150]
            desc = _clean_opt(exp.get("description"))
            if not title and not comp and not desc:
                continue
            key = (title.lower(), comp.lower())
            if key not in existing_exp:
                cur.execute(
                    """
                    INSERT INTO public.experience (candidate_id, job_title, company, start_date, end_date, description)
                    VALUES (%s::uuid, %s, %s, %s, %s, %s)
                    """,
                    (
                        candidate_id,
                        title,
                        comp,
                        _clean_opt(exp.get("start_date"))[:50] if exp.get("start_date") else None,
                        _clean_opt(exp.get("end_date"))[:50] if exp.get("end_date") else None,
                        desc[:4000] if desc else None,
                    ),
                )
                existing_exp.add(key)

    # Projects
    proj_list = list(pd.get("projects_items") or pd.get("projects") or [])
    cur.execute("SELECT project_name FROM public.projects WHERE candidate_id = %s::uuid", (candidate_id,))
    existing_proj = {str(r.get("project_name") or "").strip().lower() for r in cur.fetchall()}
    if proj_list and (not backfill_only or not existing_proj):
        for pr in proj_list:
            if not isinstance(pr, dict):
                continue
            pname = str(pr.get("project_name") or "").strip()[:150]
            pdesc = _clean_opt(pr.get("description"))
            if not pname and not pdesc:
                continue
            key = pname.lower()
            if key not in existing_proj:
                tech = _clean_opt(pr.get("technologies"))
                purl = _clean_opt(pr.get("project_url"))
                cur.execute(
                    """
                    INSERT INTO public.projects (candidate_id, project_name, description, technologies, project_url)
                    VALUES (%s::uuid, %s, %s, %s, %s)
                    """,
                    (
                        candidate_id,
                        pname or "Project",
                        pdesc[:4000] if pdesc else None,
                        tech[:400] if tech else None,
                        purl[:300] if purl else None,
                    ),
                )
                existing_proj.add(key)

    # Certifications
    cert_list = list(pd.get("certifications_items") or quals.get("certifications") or pd.get("certifications") or [])
    cur.execute("SELECT certification_name FROM public.certifications WHERE candidate_id = %s::uuid", (candidate_id,))
    existing_certs = {str(r.get("certification_name") or "").strip().lower() for r in cur.fetchall()}
    if cert_list and (not backfill_only or not existing_certs):
        for cert in cert_list:
            if not isinstance(cert, dict):
                continue
            cname = str(cert.get("certification_name") or "").strip()[:200]
            if not cname:
                continue
            key = cname.lower()
            if key not in existing_certs:
                org = _clean_opt(cert.get("issuing_organization"))
                idate = _clean_opt(cert.get("issue_date"))
                curl = _clean_opt(cert.get("credential_url"))
                cur.execute(
                    """
                    INSERT INTO public.certifications (candidate_id, certification_name, issuing_organization, issue_date, credential_url)
                    VALUES (%s::uuid, %s, %s, %s, %s)
                    """,
                    (
                        candidate_id,
                        cname,
                        org[:150] if org else None,
                        idate[:50] if idate else None,
                        curl[:300] if curl else None,
                    ),
                )
                existing_certs.add(key)

    return recalculate_completion(cur, candidate_id)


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
    if latest_resume and isinstance(latest_resume.get("parsed_data"), dict):
        from app.parser.extract import enrich_structured_profile

        latest_resume["parsed_data"] = enrich_structured_profile(latest_resume["parsed_data"])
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
            data = _fetch_full_profile(cur, cid)
            latest_res = data.get("latest_resume") or {}
            parsed_payload = latest_res.get("parsed_data") if isinstance(latest_res.get("parsed_data"), dict) else None
            if latest_res.get("upload_status") == "parsed" and parsed_payload:
                prof_row = data.get("profile") or {}
                missing_scalars = any(
                    not (prof_row.get(k) or "").strip()
                    for k in ("phone", "location", "summary", "linkedin_url", "github_url", "portfolio_url")
                )
                missing_sections = (
                    not data["skills"]
                    or not data["education"]
                    or not data["experience"]
                    or not data["projects"]
                    or not data["certifications"]
                )
                if missing_scalars or missing_sections:
                    sync_parsed_resume_to_profile(cur, cid, parsed_payload, backfill_only=True)
                    data = _fetch_full_profile(cur, cid)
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/skills/{skill_id}")
def delete_skill(skill_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.skills WHERE id = %s::uuid AND candidate_id = %s::uuid", (skill_id, cid))
            recalculate_completion(cur, cid)
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/education/{item_id}")
def delete_education(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.education WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/experience/{item_id}")
def delete_experience(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.experience WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/projects/{item_id}")
def delete_project(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.projects WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
            conn.commit()
            return _fetch_full_profile(cur, cid)


@router.delete("/certifications/{item_id}")
def delete_certification(item_id: str, candidate: dict = Depends(require_candidate)):
    cid = candidate["id"]
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.certifications WHERE id = %s::uuid AND candidate_id = %s::uuid", (item_id, cid))
            recalculate_completion(cur, cid)
            log_candidate_activity(
                cur=cur,
                candidate_id=cid,
                candidate_name=candidate.get("full_name") or "",
                candidate_email=candidate.get("email") or "",
                event_type="profile_updated",
                action_label="Profile Updated",
                description="Updated candidate profile details",
            )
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
    has_resume = any(r.get("upload_status") == "parsed" for r in (hydrated.get("resume_history") or []))
    saved_entries_cnt = (
        len(hydrated["skills"])
        + len(hydrated["education"])
        + len(hydrated["experience"])
        + len(hydrated["projects"])
        + len(hydrated["certifications"])
        + (1 if (p.get("summary") or "").strip() else 0)
    )
    has_eval_profile = has_resume or saved_entries_cnt > 0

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
            "match_score": ev["matching_score"] if has_eval_profile else 0.0,
            "skill_score": ev["skill_score"] if has_eval_profile else 0.0,
            "semantic_score": ev["semantic_score"] if has_eval_profile else 0.0,
            "match_tier": ev["match_tier"] if has_eval_profile else "Low Fit",
            "matched_skills": ev["Matched Skills"] if has_eval_profile else [],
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


_ROLE_SKILL_FALLBACKS: dict[str, list[str]] = {
    "frontend developer": ["JavaScript", "TypeScript", "React", "HTML", "CSS", "REST API", "Git", "Testing"],
    "html developer": ["HTML", "CSS", "JavaScript", "Accessibility", "Responsive Design", "Git", "Testing"],
    "domain architect": ["System Design", "Microservices", "Cloud Architecture", "AWS", "PostgreSQL", "Security", "API Design", "Docker"],
    "backend developer": ["Python", "FastAPI", "PostgreSQL", "Docker", "REST API", "Redis", "Git", "Testing"],
    "cloud engineer": ["AWS", "Docker", "Kubernetes", "CI/CD", "Terraform", "Linux", "Monitoring"],
    "ai engineer": ["Python", "Transformers", "LangChain", "FastAPI", "NLP", "PyTorch", "Docker", "Vector Search"],
    "devops engineer": ["Docker", "Kubernetes", "CI/CD", "AWS", "Terraform", "Linux", "Monitoring"],
    "business analyst": ["SQL", "Excel", "Data Visualization", "Requirements Gathering", "KPI Analysis", "Stakeholder Management"],
}


def _resolve_role_job_spec(role_name: str) -> dict:
    clean = (role_name or "").strip() or "Data Scientist"
    low = clean.lower()
    for preset in _BENCHMARK_ROLES:
        if preset["job_role"].lower() == low:
            return preset

    skills = _ROLE_SKILL_FALLBACKS.get(low)
    if not skills:
        if "frontend" in low or "ui" in low or "react" in low:
            skills = _ROLE_SKILL_FALLBACKS["frontend developer"]
        elif "html" in low or "web" in low:
            skills = _ROLE_SKILL_FALLBACKS["html developer"]
        elif "architect" in low:
            skills = _ROLE_SKILL_FALLBACKS["domain architect"]
        elif "data" in low or "ml" in low:
            skills = _BENCHMARK_ROLES[0]["required_skills"]
        elif "cloud" in low or "devops" in low:
            skills = _ROLE_SKILL_FALLBACKS["cloud engineer"]
        else:
            skills = ["Python", "SQL", "System Design", "API Design", "Docker", "Testing", "CI/CD"]

    return {
        "job_role": clean,
        "required_skills": list(skills),
        "preferred_skills": ["System Design", "SQL Indexing", "CI/CD"],
        "min_experience_years": 2,
        "education_requirements": ["Bachelor's"],
        "raw_text": f"{clean} role requiring {', '.join(skills)}.",
    }


def _anonymous_slot_label(idx: int) -> str:
    """Convert 0-based index into Candidate A..Z or Candidate A1.. labels with zero PII."""
    if idx < 26:
        return f"Candidate {chr(65 + idx)}"
    return f"Candidate {chr(65 + (idx // 26) - 1)}{idx % 26 + 1}"


@router.get("/benchmarks")
def get_candidate_benchmarks(
    role: str = Query(default="", max_length=120),
    candidate: dict = Depends(require_candidate),
):
    """
    Return strictly anonymized peer benchmark metrics & prep topics for the requested job role.
    Never exposes names, emails, user IDs, or resume links of other applicants.
    """
    from app.candidate_data import fetch_all_hydrated_candidates, fetch_hydrated_candidate_detail
    from app.m4_store import ensure_milestone4_tables
    from interview.db_store import ensure_milestone3_tables
    from matching.evaluate import evaluate_candidate

    ensure_milestone3_tables()
    ensure_milestone4_tables()

    cid = str(candidate["id"])
    cemail = (candidate.get("email") or "").strip().lower()
    target_role = (role or "").strip()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if not target_role:
                cur.execute(
                    """
                    SELECT job_role FROM public.interview_reports
                    WHERE candidate_id = %s::uuid OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s)
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (cid, cemail, cemail),
                )
                first_rep = cur.fetchone()
                if first_rep and first_rep.get("job_role"):
                    target_role = str(first_rep["job_role"]).strip()
                else:
                    target_role = "Data Scientist"

            role_key = target_role.lower()

            cur.execute(
                """
                SELECT candidate_id::text AS candidate_id, LOWER(COALESCE(candidate_email, '')) AS email,
                       overall_score::float AS score, missing_concepts, created_at
                FROM public.interview_reports
                WHERE LOWER(COALESCE(job_role, '')) = %s
                ORDER BY created_at DESC
                """,
                (role_key,),
            )
            role_reports = cur.fetchall()

            cur.execute(
                """
                SELECT candidate_id::text AS candidate_id, LOWER(COALESCE(candidate_email, '')) AS email,
                       COALESCE(final_score, voice_score)::float AS score, missing_keywords, created_at
                FROM public.voice_screenings
                WHERE LOWER(COALESCE(job_role, '')) = %s
                ORDER BY created_at DESC
                """,
                (role_key,),
            )
            role_voice = cur.fetchall()

    # Build internal-only anonymized applicant score map (internal key is never returned)
    applicant_scores: dict[str, dict] = {}
    my_key = f"me:{cid}"
    my_missing_topics: list[str] = []
    seen_missing_lower: set[str] = set()

    def _add_missing_topic(raw_topic: str) -> None:
        clean_t = str(raw_topic or "").strip()
        if clean_t and clean_t.lower() not in seen_missing_lower:
            seen_missing_lower.add(clean_t.lower())
            my_missing_topics.append(clean_t)

    def _is_me(row_cid: str | None, row_email: str | None) -> bool:
        return (row_cid and str(row_cid) == cid) or (cemail and row_email and row_email.lower() == cemail)

    for rep in role_reports:
        is_self = _is_me(rep.get("candidate_id"), rep.get("email"))
        bucket = my_key if is_self else f"peer:{rep.get('candidate_id') or rep.get('email') or len(applicant_scores)}"
        if bucket not in applicant_scores:
            applicant_scores[bucket] = {
                "is_me": is_self,
                "score": round(max(0.0, min(100.0, float(rep.get("score") or 0.0))), 1),
                "source": "Interview Score",
            }
        if is_self:
            for mc in (rep.get("missing_concepts") or []):
                _add_missing_topic(mc)

    for vr in role_voice:
        is_self = _is_me(vr.get("candidate_id"), vr.get("email"))
        bucket = my_key if is_self else f"peer:{vr.get('candidate_id') or vr.get('email') or len(applicant_scores)}"
        if bucket not in applicant_scores:
            applicant_scores[bucket] = {
                "is_me": is_self,
                "score": round(max(0.0, min(100.0, float(vr.get("score") or 0.0))), 1),
                "source": "Voice Screening Score",
            }
        if is_self:
            for mk in (vr.get("missing_keywords") or []):
                _add_missing_topic(mk)

    job_spec = _resolve_role_job_spec(target_role)
    my_profile = fetch_hydrated_candidate_detail(cid)
    all_candidates = fetch_all_hydrated_candidates()

    # Evaluate candidate's own profile against job spec for skill gaps & fallback score
    my_eval = None
    my_skills_lower: set[str] = set()
    has_profile_eval_data = False
    if my_profile:
        p = my_profile["profile"]
        has_resume = any(r.get("upload_status") == "parsed" for r in (my_profile.get("resume_history") or []))
        has_entries = bool(
            my_profile["skills"]
            or my_profile["education"]
            or my_profile["experience"]
            or my_profile["projects"]
            or my_profile["certifications"]
            or (p.get("summary") or "").strip()
        )
        has_profile_eval_data = has_resume or has_entries
        my_skills_list = [s["skill_name"] for s in my_profile["skills"]]
        my_skills_lower = {sk.lower() for sk in my_skills_list}
        my_eval = evaluate_candidate(
            {
                "id": p["id"],
                "full_name": p["full_name"],
                "email": p["email"],
                "summary": p.get("summary"),
                "skills": my_skills_list,
                "education": my_profile["education"],
                "experience": my_profile["experience"],
                "projects": my_profile["projects"],
                "certifications": my_profile["certifications"],
                "resume_text": my_profile.get("resume_text") or "",
                "experience_years": my_profile.get("experience_years"),
            },
            job_spec,
        )
        for ms in (my_eval.get("Missing Skills") or []):
            _add_missing_topic(ms)

    is_self_evaluated = (my_key in applicant_scores) or has_profile_eval_data
    if my_key not in applicant_scores and has_profile_eval_data:
        fallback_my_score = float((my_eval or {}).get("matching_score") or 0.0)
        applicant_scores[my_key] = {
            "is_me": True,
            "score": round(fallback_my_score, 1),
            "source": "Resume Match Score",
        }

    # Ensure meaningful peer cohort using anonymized profile evaluations if fewer than 3 peers exist for this role
    top_peer_skills: list[str] = []
    if all_candidates:
        for cand_row in all_candidates:
            cand_id = str(cand_row.get("id") or "")
            cand_em = str(cand_row.get("email") or "").strip().lower()
            if _is_me(cand_id, cand_em):
                continue
            cand_has_data = bool(
                cand_row.get("skills")
                or cand_row.get("education")
                or cand_row.get("experience")
                or cand_row.get("projects")
                or (cand_row.get("resume_text") or "").strip()
            )
            if not cand_has_data:
                continue
            ev = evaluate_candidate(cand_row, job_spec)
            sc = round(float(ev.get("matching_score") or 0.0), 1)
            if len(applicant_scores) < 6:
                bucket = f"peer:{cand_id}"
                if bucket not in applicant_scores:
                    applicant_scores[bucket] = {
                        "is_me": False,
                        "score": sc,
                        "source": "Benchmark Cohort",
                    }
            if sc >= 65.0:
                for sk in (cand_row.get("skills") or []):
                    if str(sk).strip().lower() not in my_skills_lower:
                        top_peer_skills.append(str(sk).strip())

    for p_sk in top_peer_skills:
        if len(my_missing_topics) >= 5:
            break
        _add_missing_topic(p_sk)

    if not my_missing_topics:
        for extra in ["System Design", "SQL Indexing", "CI/CD Pipelines"]:
            if len(my_missing_topics) >= 3:
                break
            _add_missing_topic(extra)

    cohort = sorted(
        applicant_scores.values(),
        key=lambda item: (item["score"], 1 if item["is_me"] else 0),
        reverse=True,
    )
    total_applicants = len(cohort)
    avg_score = round(sum(x["score"] for x in cohort) / total_applicants, 1) if total_applicants else 0.0
    top_score = round(max(x["score"] for x in cohort), 1) if cohort else 0.0

    if is_self_evaluated and my_key in applicant_scores:
        my_score = applicant_scores[my_key]["score"]
        score_source = applicant_scores[my_key]["source"]
        my_rank = next((i + 1 for i, item in enumerate(cohort) if item["is_me"]), 1)
        percentile = max(1, min(100, round((my_rank / max(total_applicants, 1)) * 100)))
        percentile_label = f"Top {percentile}%"
    else:
        my_score = 0.0
        score_source = "Upload a resume to calculate your match score"
        my_rank = None
        percentile = None
        percentile_label = "Unranked"

    anonymous_scores: list[str] = []
    anonymous_breakdown: list[dict] = []
    peer_idx = 0
    for item in cohort:
        if item["is_me"]:
            label = "You"
        else:
            label = _anonymous_slot_label(peer_idx)
            peer_idx += 1
        score_val = round(float(item["score"]), 1)
        anonymous_scores.append(f"{label}: {score_val:.1f}%")
        anonymous_breakdown.append({
            "label": label,
            "score": score_val,
            "is_you": bool(item["is_me"]),
        })

    return {
        "role": target_role,
        "is_evaluated": is_self_evaluated,
        "total_applicants": total_applicants,
        "my_score": my_score,
        "avg_score": avg_score,
        "top_score": top_score,
        "my_rank": my_rank,
        "percentile": percentile,
        "percentile_label": percentile_label,
        "score_source": score_source,
        "top_missing_topics": my_missing_topics[:5],
        "anonymous_scores": anonymous_scores,
        "anonymous_breakdown": anonymous_breakdown,
    }
