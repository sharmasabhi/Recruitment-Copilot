"""Admin/HR-only Milestone 2 routes: JD Parsing, Candidate Matching & Skill Gap Reports."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth import require_hr_or_admin
from app.candidate_data import fetch_all_hydrated_candidates, fetch_hydrated_candidate_detail
from matching.evaluate import evaluate_candidate, rank_candidates
from matching.jd_parser import parse_jd_text, read_jd_file
from matching.normalizer import normalize_skill

router = APIRouter(tags=["matching"])

_STATE_LOCK = threading.Lock()
_STATE: dict[str, Any] = {
    "current_job": None,
    "reports_by_candidate": {},
}

ALLOWED_JD_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_JD_MB = int(os.getenv("MAX_UPLOAD_MB") or "10")


def _set_current_job(job: dict[str, Any]) -> None:
    with _STATE_LOCK:
        _STATE["current_job"] = job


def get_active_job() -> dict[str, Any] | None:
    with _STATE_LOCK:
        return _STATE["current_job"]


def get_matching_summary() -> dict[str, Any]:
    with _STATE_LOCK:
        job = _STATE["current_job"]
        reports = list(_STATE["reports_by_candidate"].values())
    if not reports:
        return {
            "active_job_descriptions": 1 if job else 0,
            "avg_match_score": None,
            "evaluated_count": 0,
            "qualified_count": 0,
            "strong_fit_count": 0,
            "moderate_fit_count": 0,
            "low_fit_count": 0,
            "qualification_rate": 0.0,
            "score_distribution": {"strong": 0, "good": 0, "partial": 0, "low": 0},
        }
    scores = [float(r.get("matching_score") or 0) for r in reports]
    strong_fit = sum(1 for s in scores if s >= 85.0)
    moderate_fit = sum(1 for s in scores if 60.0 <= s < 85.0)
    low_fit = sum(1 for s in scores if s < 60.0)
    qualified = strong_fit + moderate_fit
    qual_rate = round((qualified / len(scores)) * 100.0, 1) if scores else 0.0
    return {
        "active_job_descriptions": 1 if job else 0,
        "avg_match_score": round(sum(scores) / len(scores), 1),
        "evaluated_count": len(scores),
        "qualified_count": qualified,
        "strong_fit_count": strong_fit,
        "moderate_fit_count": moderate_fit,
        "low_fit_count": low_fit,
        "qualification_rate": qual_rate,
        "score_distribution": {
            "strong": sum(1 for s in scores if s >= 85.0),
            "good": sum(1 for s in scores if 65.0 <= s < 85.0),
            "partial": sum(1 for s in scores if 40.0 <= s < 65.0),
            "low": sum(1 for s in scores if s < 40.0),
        },
    }


def _cache_reports(ranked: list[dict[str, Any]]) -> None:
    with _STATE_LOCK:
        _STATE["reports_by_candidate"] = {
            str(item["candidate_id"]): item
            for item in ranked
            if item.get("candidate_id")
        }


def _get_cached_report(candidate_id: str) -> dict[str, Any] | None:
    with _STATE_LOCK:
        return _STATE["reports_by_candidate"].get(candidate_id)


def get_cached_candidate_score(candidate_id: str) -> float | None:
    report = _get_cached_report(candidate_id)
    if not report:
        return None
    val = report.get("matching_score")
    return float(val) if val is not None else None


def get_skill_gap_trends(limit: int = 8) -> list[dict[str, Any]]:
    with _STATE_LOCK:
        reports = list(_STATE["reports_by_candidate"].values())
    if not reports:
        return []
    counts: dict[str, int] = {}
    for rep in reports:
        gap = rep.get("skill_gap_report") or {}
        for sk in gap.get("Missing Skills") or rep.get("missing_skills") or []:
            clean = normalize_skill(str(sk or ""))
            if clean:
                counts[clean] = counts.get(clean, 0) + 1
    ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:limit]
    total = len(reports)
    return [
        {
            "skill": sk,
            "missing_count": cnt,
            "affected_pct": round((cnt / total) * 100.0, 1) if total else 0.0,
        }
        for sk, cnt in ranked
    ]


def remove_cached_report(candidate_id: str) -> None:
    with _STATE_LOCK:
        _STATE["reports_by_candidate"].pop(str(candidate_id), None)


def _to_scoring_candidate(hydrated: dict[str, Any]) -> dict[str, Any]:
    p = hydrated["profile"]
    return {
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


@router.post("/parse-jd")
@router.post("/api/admin/parse-jd")
async def parse_jd_endpoint(request: Request, _admin_user: dict = Depends(require_hr_or_admin)):
    """Parse raw JD text or an uploaded JD file (PDF/DOCX/TXT/MD) into normalized requirements."""
    content_type = (request.headers.get("content-type") or "").lower()
    jd_text = ""
    job_role = None
    explicit_skills: list[str] = []

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        jd_text = str(form.get("jd_text") or "")
        job_role = str(form.get("job_role") or "").strip() or None
        raw_skills = str(form.get("required_skills") or "").strip()
        if raw_skills:
            explicit_skills = [s.strip() for s in raw_skills.split(",") if s.strip()]

        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            filename = getattr(upload, "filename", "") or ""
            suffix = Path(filename).suffix.lower()
            if suffix not in ALLOWED_JD_EXTENSIONS:
                raise HTTPException(status_code=400, detail="Upload a PDF, DOCX, TXT, or MD job description file.")
            content = await upload.read()
            if not content:
                raise HTTPException(status_code=400, detail="Uploaded JD file is empty.")
            if len(content) > MAX_JD_MB * 1024 * 1024:
                raise HTTPException(status_code=413, detail=f"JD file exceeds the {MAX_JD_MB} MB limit.")
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(content)
                tmp_path = tmp.name
            try:
                file_text = read_jd_file(tmp_path)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Could not read JD file: {exc}") from exc
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            jd_text = f"{jd_text}\n{file_text}".strip() if jd_text.strip() else file_text
    else:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if isinstance(body, dict):
            jd_text = str(body.get("jd_text") or body.get("text") or "")
            job_role = (body.get("job_role") or body.get("title") or "").strip() or None
            req_skills = body.get("required_skills")
            if isinstance(req_skills, list):
                explicit_skills = [str(s) for s in req_skills if str(s).strip()]

    try:
        parsed_job = parse_jd_text(jd_text, job_role=job_role, explicit_skills=explicit_skills)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _set_current_job(parsed_job)
    return {"status": "ok", "job": parsed_job}


@router.post("/match-candidates")
@router.post("/api/admin/match-candidates")
async def match_candidates_endpoint(request: Request, _admin_user: dict = Depends(require_hr_or_admin)):
    """Rank all candidates against the active or provided JD and generate 100% skill gap reports."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}

    jd_text = str(body.get("jd_text") or body.get("text") or "").strip()
    job_role = str(body.get("job_role") or body.get("title") or "").strip() or None
    explicit_skills = body.get("required_skills")
    if not isinstance(explicit_skills, list):
        explicit_skills = []

    if jd_text or explicit_skills:
        try:
            current_job = parse_jd_text(jd_text, job_role=job_role, explicit_skills=[str(s) for s in explicit_skills])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _set_current_job(current_job)
    else:
        current_job = get_active_job()
        if not current_job:
            raise HTTPException(
                status_code=400,
                detail="No active Job Description found. Parse a JD first or include jd_text in the request.",
            )

    custom_candidates = body.get("candidates")
    if isinstance(custom_candidates, list):
        candidates = custom_candidates
    else:
        candidates = fetch_all_hydrated_candidates()

    ranked = rank_candidates(candidates, current_job)
    _cache_reports(ranked)

    top_ranked = ranked[:10]
    reports = [item["skill_gap_report"] for item in top_ranked]
    avg_score = round(sum(item["matching_score"] for item in top_ranked) / len(top_ranked), 1) if top_ranked else 0.0
    strong_count = sum(1 for item in top_ranked if item["matching_score"] >= 85.0)
    backend_name = top_ranked[0]["embedding_backend"] if top_ranked else "semantic-concept-tfidf-fallback"

    return {
        "status": "ok",
        "job": current_job,
        "total_candidates": len(top_ranked),
        "total_evaluated": len(ranked),
        "reports_generated": len(reports),
        "coverage_percent": 100.0 if top_ranked else 0.0,
        "strong_matches": strong_count,
        "average_score": avg_score,
        "embedding_backend": backend_name,
        "ranked_candidates": top_ranked,
        "skill_gap_reports": reports,
    }


@router.get("/skill-gap-report/{candidate_id}")
@router.get("/api/admin/skill-gap-report/{candidate_id}")
def get_skill_gap_report(
    candidate_id: str,
    jd_text: str | None = Query(default=None),
    job_role: str | None = Query(default=None),
    _admin_user: dict = Depends(require_hr_or_admin),
):
    """Fetch an individual candidate's structured Skill Gap & Learning Path report (Admin/HR only)."""
    if jd_text and jd_text.strip():
        job = parse_jd_text(jd_text, job_role=job_role)
        _set_current_job(job)
    else:
        job = get_active_job()

    if not job:
        cached = _get_cached_report(candidate_id)
        if cached:
            return {
                **cached["skill_gap_report"],
                "details": cached,
            }
        raise HTTPException(
            status_code=400,
            detail="No active Job Description found. Parse a JD or run candidate matching first.",
        )

    hydrated = fetch_hydrated_candidate_detail(candidate_id)
    if hydrated:
        evaluated = evaluate_candidate(_to_scoring_candidate(hydrated), job)
        return {
            **evaluated["skill_gap_report"],
            "details": evaluated,
        }

    cached = _get_cached_report(candidate_id)
    if cached:
        return {
            **cached["skill_gap_report"],
            "details": cached,
        }

    raise HTTPException(status_code=404, detail="Candidate not found.")
