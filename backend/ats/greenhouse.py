"""Greenhouse Harvest API connector with realistic sandbox fallback."""

from __future__ import annotations

import os
from typing import Any

from ats._base import try_live_json_request

PROVIDER = "greenhouse"

_SANDBOX_CANDIDATES: list[dict[str, Any]] = [
    {
        "external_id": "gh-1041",
        "full_name": "Elena Rostova",
        "email": "elena.rostova@greenhouse-demo.io",
        "phone": "+1-555-310-1041",
        "location": "San Francisco, CA",
        "summary": "Senior Data Scientist specializing in NLP, PyTorch, and AWS production ML pipelines.",
        "skills": ["Python", "Machine Learning", "PyTorch", "SQL", "AWS", "Docker", "FastAPI"],
        "education": [{"degree": "M.S. in Data Science", "institution": "UC Berkeley", "graduation_year": 2021}],
        "experience": [{"job_title": "Senior Data Scientist", "company": "MetricFlow", "start_date": "2022", "end_date": "Present", "description": "Built ranking and NLP scoring services on AWS."}],
    },
    {
        "external_id": "gh-1042",
        "full_name": "Marcus Vance",
        "email": "marcus.vance@greenhouse-demo.io",
        "phone": "+1-555-310-1042",
        "location": "Austin, TX",
        "summary": "Backend Developer focused on Python, FastAPI, PostgreSQL, and distributed queues.",
        "skills": ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker", "Kubernetes", "REST API"],
        "education": [{"degree": "B.S. in Computer Science", "institution": "UT Austin", "graduation_year": 2020}],
        "experience": [{"job_title": "Backend Engineer", "company": "ScaleGrid", "start_date": "2021", "end_date": "Present", "description": "Designed high-throughput REST APIs and PostgreSQL schemas."}],
    },
]


def is_live_configured() -> bool:
    return bool(os.getenv("GREENHOUSE_API_KEY", "").strip())


def fetch_candidates() -> dict[str, Any]:
    api_key = os.getenv("GREENHOUSE_API_KEY", "").strip()
    if api_key:
        data = try_live_json_request(
            "https://harvest.greenhouse.io/v1/candidates?per_page=25",
            basic_user=api_key,
        )
        if isinstance(data, list):
            normalized = []
            for item in data:
                emails = item.get("email_addresses") or []
                email = emails[0].get("value") if emails and isinstance(emails[0], dict) else ""
                if not email:
                    continue
                full_name = f"{item.get('first_name', '')} {item.get('last_name', '')}".strip() or email
                normalized.append({
                    "external_id": str(item.get("id", "")),
                    "full_name": full_name,
                    "email": email.lower(),
                    "summary": item.get("title") or "Synced from Greenhouse Harvest API",
                    "skills": [str(t) for t in (item.get("tags") or []) if str(t).strip()],
                    "education": [],
                    "experience": [],
                })
            return {"provider": PROVIDER, "mode": "live", "candidates": normalized}

    return {"provider": PROVIDER, "mode": "sandbox", "candidates": list(_SANDBOX_CANDIDATES)}


def update_candidate_status(candidate_id: str, status: str, summary: str) -> dict[str, Any]:
    api_key = os.getenv("GREENHOUSE_API_KEY", "").strip()
    if api_key and str(candidate_id).isdigit():
        res = try_live_json_request(
            f"https://harvest.greenhouse.io/v1/candidates/{candidate_id}/activity_feed/notes",
            method="POST",
            basic_user=api_key,
            headers={"On-Behalf-Of": os.getenv("GREENHOUSE_USER_ID", "")},
            payload={"body": f"[{status}] {summary}", "visibility": "private"},
        )
        if res is not None:
            return {"provider": PROVIDER, "mode": "live", "candidate_id": candidate_id, "status": status, "updated": True}

    return {
        "provider": PROVIDER,
        "mode": "sandbox",
        "candidate_id": candidate_id,
        "status": status,
        "summary": summary,
        "updated": True,
    }
