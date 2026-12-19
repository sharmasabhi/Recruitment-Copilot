"""Milestone 4 FastAPI routes: UAT Feedback & User Satisfaction Score (>=85% target)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.auth import get_current_user
from feedback_service import get_feedback_summary, save_feedback_entry

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


class FeedbackRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(default="", max_length=2000)
    module: str = Field(default="Overall Platform", max_length=100)


@router.post("")
@router.post("/")
def api_submit_feedback(body: FeedbackRequest, current_user: dict = Depends(get_current_user)):
    """Store UAT rating (1–5) + comment and return recalculated User Satisfaction Score (%)."""
    result = save_feedback_entry(
        rating=body.rating,
        comment=body.comment,
        module=body.module,
        user=current_user,
    )
    return {
        "status": "ok",
        "message": "Feedback recorded successfully.",
        **result,
    }


@router.get("/summary")
def api_feedback_summary(
    limit: int = Query(default=25, ge=1, le=100),
    _current_user: dict = Depends(get_current_user),
):
    """Return total_responses, avg_rating, satisfaction_pct, target status (>=85%), and recent entries."""
    return get_feedback_summary(limit=limit)
