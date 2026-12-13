"""Workday Recruiting API connector with realistic sandbox fallback."""

from __future__ import annotations

import os
from typing import Any

from ats._base import try_live_json_request

PROVIDER = "workday"

_SANDBOX_CANDIDATES: list[dict[str, Any]] = [
    {
        "external_id": "wd-4081",
        "full_name": "Hannah Lindqvist",
        "email": "hannah.lindqvist@workday-demo.io",
        "phone": "+1-555-640-4081",
        "location": "Seattle, WA",
        "summary": "DevOps & Platform Engineer automating Kubernetes GitOps, CI/CD, and observability.",
        "skills": ["Docker", "Kubernetes", "GitHub Actions", "CI/CD", "Terraform", "AWS", "Linux"],
        "education": [{"degree": "M.S. in Distributed Systems", "institution": "KTH Royal Institute", "graduation_year": 2020}],
        "experience": [{"job_title": "Lead DevOps Engineer", "company": "NordicCloud", "start_date": "2021", "end_date": "Present", "description": "Built GitOps pipelines and Prometheus/Grafana alerting."}],
    },
]


def is_live_configured() -> bool:
    return bool(os.getenv("WORKDAY_API_URL", "").strip() and os.getenv("WORKDAY_TOKEN", "").strip())


def fetch_candidates() -> dict[str, Any]:
    api_url = os.getenv("WORKDAY_API_URL", "").strip().rstrip("/")
    token = os.getenv("WORKDAY_TOKEN", "").strip()
    if api_url and token:
        data = try_live_json_request(
            f"{api_url}/candidates",
            headers={"Authorization": f"Bearer {token}"},
        )
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            normalized = []
            for item in data["data"]:
                email = (item.get("email") or "").strip().lower()
                if not email:
                    continue
                normalized.append({
                    "external_id": str(item.get("id", "")),
                    "full_name": item.get("name") or email,
                    "email": email,
                    "summary": item.get("summary") or "Synced from Workday Recruiting",
                    "skills": [str(s) for s in (item.get("skills") or []) if str(s).strip()],
                    "education": [],
                    "experience": [],
                })
            return {"provider": PROVIDER, "mode": "live", "candidates": normalized}

    return {"provider": PROVIDER, "mode": "sandbox", "candidates": list(_SANDBOX_CANDIDATES)}


def update_candidate_status(candidate_id: str, status: str, summary: str) -> dict[str, Any]:
    api_url = os.getenv("WORKDAY_API_URL", "").strip().rstrip("/")
    token = os.getenv("WORKDAY_TOKEN", "").strip()
    if api_url and token and not str(candidate_id).startswith("wd-"):
        res = try_live_json_request(
            f"{api_url}/candidates/{candidate_id}/status",
            method="POST",
            headers={"Authorization": f"Bearer {token}"},
            payload={"status": status, "summary": summary},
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
