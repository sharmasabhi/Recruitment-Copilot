"""Milestone 4 Feedback & UAT service: stores survey ratings and computes User Satisfaction Score."""

from __future__ import annotations

from typing import Any

from app.db import get_db_connection
from app.m4_store import ensure_milestone4_tables

UAT_TARGET_SATISFACTION_PCT = 85.0


def calculate_satisfaction_summary(ratings: list[int | float]) -> dict[str, Any]:
    """Compute UAT User Satisfaction Score (%) from 1–5 scale ratings against >=85% target."""
    clean = [int(round(float(r))) for r in (ratings or []) if r is not None and 1 <= float(r) <= 5]
    dist = {str(star): 0 for star in range(1, 6)}
    for r in clean:
        dist[str(r)] += 1

    total = len(clean)
    if total == 0:
        return {
            "total_responses": 0,
            "avg_rating": 0.0,
            "satisfaction_pct": 0.0,
            "target_pct": UAT_TARGET_SATISFACTION_PCT,
            "target_met": False,
            "rating_distribution": dist,
        }

    avg_rating = round(sum(clean) / total, 2)
    satisfaction_pct = round((avg_rating / 5.0) * 100.0, 1)
    return {
        "total_responses": total,
        "avg_rating": avg_rating,
        "satisfaction_pct": satisfaction_pct,
        "target_pct": UAT_TARGET_SATISFACTION_PCT,
        "target_met": satisfaction_pct >= UAT_TARGET_SATISFACTION_PCT,
        "rating_distribution": dist,
    }


def save_feedback_entry(
    rating: int,
    comment: str = "",
    module: str = "Overall Platform",
    user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a UAT rating (1–5) and optional comment in PostgreSQL and return updated summary."""
    ensure_milestone4_tables()
    clean_rating = max(1, min(5, int(rating)))
    clean_comment = (comment or "").strip()[:2000]
    clean_module = (module or "Overall Platform").strip()[:100] or "Overall Platform"
    uid = (user or {}).get("id")
    uemail = (user or {}).get("email") or ""
    urole = (user or {}).get("role") or "hr_manager"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.feedback_uat (user_id, user_email, user_role, rating, comment, module)
                VALUES (%s::uuid, %s, %s, %s, %s, %s)
                RETURNING id::text AS id, user_email, user_role, rating, comment, module, created_at
                """,
                (uid, uemail, urole, clean_rating, clean_comment, clean_module),
            )
            saved = cur.fetchone()
        conn.commit()

    summary = get_feedback_summary()
    return {"entry": saved, "summary": summary}


def get_feedback_summary(limit: int = 25) -> dict[str, Any]:
    """Fetch stored UAT ratings and compute live User Satisfaction Score (%)."""
    ensure_milestone4_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT rating FROM public.feedback_uat ORDER BY created_at DESC")
            all_ratings = [int(row["rating"]) for row in cur.fetchall() if row.get("rating") is not None]

            cur.execute(
                """
                SELECT id::text AS id, user_email, user_role, rating, comment, module, created_at
                FROM public.feedback_uat
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (max(1, min(100, int(limit))),),
            )
            recent = cur.fetchall()

    summary = calculate_satisfaction_summary(all_ratings)
    summary["recent_feedback"] = recent
    return summary
