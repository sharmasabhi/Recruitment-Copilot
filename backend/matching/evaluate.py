"""Candidate evaluation, weighted hiring score, ranking, and 100% skill gap reports."""

from __future__ import annotations

import re
from typing import Any

from matching.embeddings import compute_semantic_score
from matching.normalizer import extract_skills_from_text, normalize_skills
from matching.skill_gap import generate_skill_gap, learning_path

YEAR_RANGE_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
EXP_YEARS_TEXT_RE = re.compile(r"(\d{1,2})\s*(?:\+|plus)?\s*(?:years?|yrs?)\s*(?:of\s+)?(?:experience|exp)?", re.I)

DEGREE_RANKS = {
    "phd": 3,
    "doctorate": 3,
    "master": 2,
    "msc": 2,
    "m.sc": 2,
    "mtech": 2,
    "m.tech": 2,
    "ms": 2,
    "m.s": 2,
    "mba": 2,
    "bachelor": 1,
    "bsc": 1,
    "b.sc": 1,
    "btech": 1,
    "b.tech": 1,
    "be": 1,
    "b.e": 1,
}


def _collect_candidate_skills(candidate: dict[str, Any]) -> list[str]:
    """Gather explicit skills plus skills mentioned in summary, experience, projects, and resume text."""
    raw_skills: list[str] = []
    for item in candidate.get("skills") or []:
        if isinstance(item, dict):
            val = item.get("skill_name") or item.get("name") or ""
        else:
            val = str(item)
        if val:
            raw_skills.append(val)

    text_chunks: list[str] = [str(candidate.get("summary") or "")]
    for exp in candidate.get("experience") or []:
        if isinstance(exp, dict):
            text_chunks.append(f"{exp.get('job_title', '')} {exp.get('description', '')}")
    for proj in candidate.get("projects") or []:
        if isinstance(proj, dict):
            text_chunks.append(f"{proj.get('project_name', '')} {proj.get('technologies', '')} {proj.get('description', '')}")
    for cert in candidate.get("certifications") or []:
        if isinstance(cert, dict):
            text_chunks.append(f"{cert.get('certification_name', '')} {cert.get('issuing_organization', '')}")
    if candidate.get("resume_text"):
        text_chunks.append(str(candidate["resume_text"]))

    inferred = extract_skills_from_text("\n".join(text_chunks))
    return normalize_skills(raw_skills + inferred)


def _build_candidate_profile_text(candidate: dict[str, Any], normalized_skills: list[str]) -> str:
    parts: list[str] = []
    if candidate.get("full_name") or candidate.get("name"):
        parts.append(f"Candidate: {candidate.get('full_name') or candidate.get('name')}")
    if candidate.get("summary"):
        parts.append(f"Summary: {candidate['summary']}")
    if normalized_skills:
        parts.append("Skills: " + ", ".join(normalized_skills))

    for exp in candidate.get("experience") or []:
        if isinstance(exp, dict):
            parts.append(
                f"Experience: {exp.get('job_title', '')} at {exp.get('company', '')} "
                f"({exp.get('start_date', '')} - {exp.get('end_date', '')}). {exp.get('description', '')}"
            )
    for edu in candidate.get("education") or []:
        if isinstance(edu, dict):
            parts.append(
                f"Education: {edu.get('degree', '')} {edu.get('field_of_study', '')} {edu.get('institution', '')}"
            )
    for proj in candidate.get("projects") or []:
        if isinstance(proj, dict):
            parts.append(
                f"Project: {proj.get('project_name', '')} ({proj.get('technologies', '')}). {proj.get('description', '')}"
            )
    for cert in candidate.get("certifications") or []:
        if isinstance(cert, dict):
            parts.append(f"Certification: {cert.get('certification_name', '')} {cert.get('issuing_organization', '')}")
    if candidate.get("resume_text"):
        parts.append(str(candidate["resume_text"])[:6000])
    return "\n".join(p for p in parts if p.strip())


def _estimate_experience_years(candidate: dict[str, Any]) -> float:
    if isinstance(candidate.get("experience_years"), (int, float)):
        return max(0.0, float(candidate["experience_years"]))

    total_years = 0.0
    exp_list = candidate.get("experience") or []
    for exp in exp_list:
        if not isinstance(exp, dict):
            continue
        start_s = str(exp.get("start_date") or "")
        end_s = str(exp.get("end_date") or "")
        s_match = YEAR_RANGE_RE.search(start_s)
        e_match = YEAR_RANGE_RE.search(end_s)
        if s_match:
            s_yr = int(s_match.group(1))
            if e_match:
                e_yr = int(e_match.group(1))
            elif "present" in end_s.lower() or "current" in end_s.lower() or not end_s.strip():
                e_yr = 2026
            else:
                e_yr = s_yr + 1
            total_years += max(0.5, min(15.0, float(e_yr - s_yr)))
        elif exp.get("job_title") or exp.get("company"):
            total_years += 1.0

    # Also check explicit mentions like "4 years of experience" in summary or resume_text.
    text = f"{candidate.get('summary') or ''}\n{candidate.get('resume_text') or ''}"
    mentioned = [int(m.group(1)) for m in EXP_YEARS_TEXT_RE.finditer(text) if int(m.group(1)) <= 30]
    if mentioned:
        total_years = max(total_years, float(max(mentioned)))
    return round(total_years, 1)


def _experience_score(candidate: dict[str, Any], min_required_years: int) -> float | None:
    if min_required_years <= 0:
        return None
    cand_years = _estimate_experience_years(candidate)
    if cand_years >= min_required_years:
        return 100.0
    if cand_years <= 0:
        return 0.0
    return round(min(100.0, max(0.0, (cand_years / min_required_years) * 100.0)), 1)


def _highest_degree_rank(education_items: list[Any], extra_text: str = "") -> int:
    best = 0
    chunks = [extra_text.lower()]
    for item in education_items or []:
        if isinstance(item, dict):
            chunks.append(f"{item.get('degree', '')} {item.get('field_of_study', '')}".lower())
        else:
            chunks.append(str(item).lower())
    joined = " ".join(chunks)
    for token, rank in DEGREE_RANKS.items():
        if re.search(rf"\b{re.escape(token)}\b", joined):
            best = max(best, rank)
    return best


def _education_score(candidate: dict[str, Any], jd_education: list[str]) -> float | None:
    if not jd_education:
        return None
    cand_edu = candidate.get("education") or []
    cand_rank = _highest_degree_rank(cand_edu, str(candidate.get("resume_text") or ""))

    req_ranks = []
    for req in jd_education:
        low = req.lower()
        if "phd" in low or "doctor" in low:
            req_ranks.append(3)
        elif "master" in low or "m." in low:
            req_ranks.append(2)
        else:
            req_ranks.append(1)
    min_req_rank = min(req_ranks) if req_ranks else 1

    if cand_rank >= min_req_rank:
        return 100.0
    if cand_rank > 0:
        return 75.0
    return 40.0 if cand_edu else 0.0


def _fit_label(score: float) -> str:
    if score >= 80.0:
        return "Strong Fit"
    if score >= 60.0:
        return "Moderate Fit"
    return "Low Fit"


def evaluate_candidate(candidate: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
    """Evaluate a single candidate against a parsed Job Description."""
    candidate_id = str(candidate.get("id") or candidate.get("candidate_id") or "")
    candidate_name = (candidate.get("full_name") or candidate.get("name") or candidate.get("email") or "Unknown Candidate").strip()
    candidate_email = (candidate.get("email") or "").strip()
    job_role = (job.get("job_role") or "Target Role").strip()

    jd_required = normalize_skills(job.get("required_skills") or [])
    jd_preferred = normalize_skills(job.get("preferred_skills") or [])
    cand_skills = _collect_candidate_skills(candidate)

    gap = generate_skill_gap(cand_skills, jd_required)
    matched_skills = gap["matched_skills"]
    missing_skills = gap["missing_skills"]
    recommendations = learning_path(missing_skills)

    # Skill score: required skills weighted heavily; preferred skills grant up to +8 bonus capped at 100.
    if jd_required:
        base_skill_pct = (len(matched_skills) / len(jd_required)) * 100.0
    else:
        base_skill_pct = 100.0 if cand_skills else 50.0

    pref_bonus = 0.0
    if jd_preferred:
        pref_gap = generate_skill_gap(cand_skills, jd_preferred)
        pref_bonus = (len(pref_gap["matched_skills"]) / len(jd_preferred)) * 8.0
    skill_score = round(min(100.0, base_skill_pct + pref_bonus), 2)

    # Semantic similarity score via SentenceTransformer or fallback vector engine.
    cand_text = _build_candidate_profile_text(candidate, cand_skills)
    jd_text = job.get("raw_text") or f"{job_role}\nRequired Skills: {', '.join(jd_required)}"
    raw_semantic_score, embedding_backend = compute_semantic_score(cand_text, jd_text)

    # Blend raw vector similarity with normalized concept overlap so strong synonym profiles stay well-calibrated.
    if jd_required and matched_skills:
        concept_alignment = (len(matched_skills) / len(jd_required)) * 100.0
        semantic_score = round(min(100.0, 0.65 * raw_semantic_score + 0.35 * concept_alignment), 2)
    else:
        semantic_score = round(raw_semantic_score, 2)

    raw_exp_score = _experience_score(candidate, int(job.get("min_experience_years") or 0))
    raw_edu_score = _education_score(candidate, list(job.get("education_requirements") or []))

    # Dynamically redistribute weights when JD experience or education is unspecified.
    w_skill = 0.50
    w_sem = 0.30
    w_exp = 0.12 if raw_exp_score is not None else 0.0
    w_edu = 0.08 if raw_edu_score is not None else 0.0

    unassigned = 1.0 - (w_skill + w_sem + w_exp + w_edu)
    if unassigned > 0.0:
        core_sum = w_skill + w_sem
        w_skill += unassigned * (w_skill / core_sum)
        w_sem += unassigned * (w_sem / core_sum)

    exp_score = float(raw_exp_score) if raw_exp_score is not None else 0.0
    edu_score = float(raw_edu_score) if raw_edu_score is not None else 0.0

    matching_score = round(
        min(
            100.0,
            max(
                0.0,
                w_skill * skill_score
                + w_sem * semantic_score
                + w_exp * exp_score
                + w_edu * edu_score,
            ),
        ),
        1,
    )

    years_exp = _estimate_experience_years(candidate)
    fit_label = _fit_label(matching_score)

    skill_gap_report = {
        "Candidate": candidate_name,
        "Job Role": job_role,
        "Match Score": matching_score,
        "Matched Skills": matched_skills,
        "Missing Skills": missing_skills,
        "Recommendations": recommendations,
    }

    return {
        "candidate_id": candidate_id,
        "name": candidate_name,
        "email": candidate_email,
        "years_of_experience": years_exp,
        "Candidate": candidate_name,
        "candidate_name": candidate_name,
        "candidate_email": candidate_email,
        "Job Role": job_role,
        "overall_score": matching_score,
        "matching_score": matching_score,
        "hiring_score": matching_score,
        "Match Score": matching_score,
        "fit_label": fit_label,
        "match_tier": fit_label,
        "skill_score": round(skill_score, 1),
        "semantic_score": round(semantic_score, 1),
        "experience_score": round(exp_score, 1),
        "education_score": round(edu_score, 1),
        "experience_years_estimated": years_exp,
        "embedding_backend": embedding_backend,
        "candidate_skills_normalized": cand_skills,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "Matched Skills": matched_skills,
        "Missing Skills": missing_skills,
        "Learning Path": recommendations,
        "Recommendations": recommendations,
        "skill_gap_report": skill_gap_report,
    }


def rank_candidates(candidates: list[dict[str, Any]], job: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate 100% of candidates and return them sorted descending by matching_score."""
    evaluated = [evaluate_candidate(cand, job) for cand in candidates]
    evaluated.sort(
        key=lambda item: (
            item["matching_score"],
            item["skill_score"],
            item["semantic_score"],
            item["candidate_name"].lower(),
        ),
        reverse=True,
    )
    for idx, item in enumerate(evaluated, start=1):
        item["rank"] = idx
    return evaluated
