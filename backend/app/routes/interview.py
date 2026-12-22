"""Milestone 3 FastAPI routes: AI Interview Assistance, Simulator, Reports & Analytics."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from app.auth import get_current_user
from interview.question_generator import clamp_question_count, generate_questions, normalize_question_type
from interview.simulator import (
    complete_session,
    get_interview_analytics,
    list_reports,
    start_session,
    submit_answer,
)

router = APIRouter(prefix="/api/interview", tags=["interview"])


def _require_admin_or_candidate(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") not in {"admin", "hr_manager", "candidate"}:
        raise HTTPException(status_code=403, detail="Authenticated platform role required.")
    return current_user


class GenerateQuestionsRequest(BaseModel):
    role: str = Field(..., min_length=1, max_length=120)
    difficulty: str = Field(default="Medium", max_length=20)
    skills: list[str] = Field(default_factory=list)
    count: int = Field(default=5)
    question_type: str = Field(default="open_ended", max_length=25)
    questions: list[dict[str, Any]] | None = Field(default=None)
    engine: str | None = Field(default=None, max_length=60)
    ats_provider: str | None = Field(default=None, max_length=40)

    @field_validator("count", mode="before")
    @classmethod
    def _clamp_count(cls, value):
        return clamp_question_count(value)

    @field_validator("question_type", mode="before")
    @classmethod
    def _norm_qtype(cls, value):
        return normalize_question_type(value)


class StartInterviewRequest(BaseModel):
    candidate_id: str | None = Field(default=None)
    candidate_name: str = Field(default="", max_length=120)
    candidate_email: str = Field(default="", max_length=254)
    role: str = Field(..., min_length=1, max_length=120)
    difficulty: str = Field(default="Medium", max_length=20)
    skills: list[str] = Field(default_factory=list)
    count: int = Field(default=5)
    question_type: str = Field(default="open_ended", max_length=25)
    questions: list[dict[str, Any]] | None = Field(default=None)
    engine: str | None = Field(default=None, max_length=60)
    ats_provider: str | None = Field(default=None, max_length=40)

    @field_validator("count", mode="before")
    @classmethod
    def _clamp_count(cls, value):
        return clamp_question_count(value)

    @field_validator("question_type", mode="before")
    @classmethod
    def _norm_qtype(cls, value):
        return normalize_question_type(value)


class SubmitAnswerRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    question_id: int = Field(..., ge=1)
    answer: str = Field(default="", max_length=12000)


class CompleteInterviewRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    ats_provider: str | None = Field(default=None, max_length=40)


@router.post("/generate-questions")
def api_generate_questions(body: GenerateQuestionsRequest, _user: dict = Depends(_require_admin_or_candidate)):
    if body.role.strip().lower() == "other":
        raise HTTPException(status_code=400, detail="Please specify a custom target role name.")
    return generate_questions(
        role=body.role,
        difficulty=body.difficulty,
        skills=body.skills,
        count=body.count,
        question_type=body.question_type,
    )


@router.post("/start")
@router.post("/start-interview")
def api_start_interview(body: StartInterviewRequest, current_user: dict = Depends(_require_admin_or_candidate)):
    if body.role.strip().lower() == "other":
        raise HTTPException(status_code=400, detail="Please specify a custom target role name.")
    is_admin = current_user.get("role") in {"admin", "hr_manager"}
    if is_admin:
        cand_id = body.candidate_id
        cand_name = body.candidate_name.strip() or "HR Preview Candidate"
        cand_email = body.candidate_email.strip()
    else:
        cand_id = current_user["id"]
        cand_name = current_user.get("full_name") or current_user.get("email") or "Candidate"
        cand_email = current_user.get("email") or ""

    session = start_session(
        candidate_id=cand_id,
        candidate_name=cand_name,
        candidate_email=cand_email,
        role=body.role,
        difficulty=body.difficulty,
        skills=body.skills,
        count=body.count,
        created_by=current_user.get("email") or current_user.get("id"),
        questions=body.questions,
        engine=body.engine,
        ats_provider=body.ats_provider,
        question_type=body.question_type,
    )
    if not is_admin and isinstance(session.get("questions"), list):
        session["questions"] = [
            {k: v for k, v in q.items() if k not in {"correct_option", "explanation"}}
            for q in session["questions"]
            if isinstance(q, dict)
        ]
    return session


@router.post("/submit-answer")
def api_submit_answer(body: SubmitAnswerRequest, current_user: dict = Depends(_require_admin_or_candidate)):
    try:
        return submit_answer(
            session_id=body.session_id,
            question_id=body.question_id,
            candidate_answer=body.answer,
            acting_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/complete")
@router.post("/final-report")
def api_complete_interview(body: CompleteInterviewRequest, current_user: dict = Depends(_require_admin_or_candidate)):
    try:
        return complete_session(
            session_id=body.session_id,
            ats_provider=body.ats_provider,
            acting_user=current_user,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reports")
def api_list_reports(
    provider: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict = Depends(_require_admin_or_candidate),
):
    is_admin = current_user.get("role") in {"admin", "hr_manager"}
    cid = None if is_admin else current_user["id"]
    reports = list_reports(candidate_id=cid, provider=provider, limit=limit)
    analytics = get_interview_analytics(candidate_id=cid, provider=provider)
    return {
        "reports": reports,
        "analytics": analytics,
    }


@router.get("/analytics")
def api_interview_analytics(
    provider: str | None = Query(default=None),
    current_user: dict = Depends(_require_admin_or_candidate),
):
    is_admin = current_user.get("role") in {"admin", "hr_manager"}
    cid = None if is_admin else current_user["id"]
    return get_interview_analytics(candidate_id=cid, provider=provider)
