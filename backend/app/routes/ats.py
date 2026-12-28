"""Milestone 3 Admin-only FastAPI routes for Multi-ATS Synchronization & Status Updates."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import require_hr_manager
from ats.sync import (
    export_ats_status_report,
    fetch_ats_logs,
    fetch_synced_candidates,
    list_ats_providers,
    normalize_ats_provider,
    push_interview_status_to_ats,
    sync_ats_candidates,
)

router = APIRouter(prefix="/api/ats", tags=["ats"])


class ATSStatusUpdateRequest(BaseModel):
    provider: str = Field(default="greenhouse", max_length=40)
    candidate_email_or_id: str = Field(..., min_length=1, max_length=254)
    candidate_name: str = Field(default="", max_length=120)
    interview_score: float = Field(default=0.0, ge=0.0, le=100.0)
    recommendation: str = Field(default="Hire", max_length=60)
    role: str = Field(default="", max_length=120)


@router.get("/providers")
def api_ats_providers(_hr: dict = Depends(require_hr_manager)):
    return {"providers": list_ats_providers()}


@router.post("/sync/{provider}")
def api_sync_ats_provider(provider: str, _hr: dict = Depends(require_hr_manager)):
    try:
        result = sync_ats_candidates(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        **result,
        "providers_status": list_ats_providers(),
    }


@router.post("/update-status")
def api_ats_update_status(body: ATSStatusUpdateRequest, _hr: dict = Depends(require_hr_manager)):
    return push_interview_status_to_ats(
        provider=body.provider,
        candidate_email_or_id=body.candidate_email_or_id,
        interview_score=body.interview_score,
        recommendation=body.recommendation,
        candidate_name=body.candidate_name,
        role=body.role,
    )


@router.get("/overview")
@router.get("/logs")
def api_ats_logs(
    provider: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _hr: dict = Depends(require_hr_manager),
):
    try:
        active_filter = normalize_ats_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "active_filter": active_filter,
        "providers": list_ats_providers(),
        "synced_candidates": fetch_synced_candidates(provider=active_filter, limit=limit),
        "logs": fetch_ats_logs(limit=limit, provider=active_filter),
    }


@router.get("/synced-candidates")
def api_ats_synced_candidates(
    provider: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    _hr: dict = Depends(require_hr_manager),
):
    try:
        active_filter = normalize_ats_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "active_filter": active_filter,
        "providers": list_ats_providers(),
        "synced_candidates": fetch_synced_candidates(provider=active_filter, limit=limit),
    }


@router.get("/export")
def api_ats_export(
    provider: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    _hr: dict = Depends(require_hr_manager),
):
    try:
        return export_ats_status_report(provider=provider, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
