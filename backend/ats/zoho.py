"""Zoho Recruit API connector with realistic sandbox fallback."""

from __future__ import annotations

import os
from typing import Any

from ats._base import try_live_json_request

PROVIDER = "zoho"

_SANDBOX_CANDIDATES: list[dict[str, Any]] = [
    {
        "external_id": "zh-3021",
        "full_name": "Arjun Mehta",
        "email": "arjun.mehta@zoho-demo.io",
        "phone": "+1-555-530-3021",
        "location": "Boston, MA",
        "summary": "Cloud Engineer focused on AWS, Terraform, Kubernetes, and zero-trust VPC architecture.",
        "skills": ["AWS", "Terraform", "Kubernetes", "Docker", "Linux", "CI/CD", "Python"],
        "education": [{"degree": "B.Tech in Information Technology", "institution": "NIT Trichy", "graduation_year": 2020}],
        "experience": [{"job_title": "Cloud Infrastructure Engineer", "company": "NimbusOps", "start_date": "2021", "end_date": "Present", "description": "Managed multi-AZ AWS clusters and Terraform modules."}],
    },
]


def is_live_configured() -> bool:
    return bool(os.getenv("ZOHO_ACCESS_TOKEN", "").strip())


def fetch_candidates() -> dict[str, Any]:
    token = os.getenv("ZOHO_ACCESS_TOKEN", "").strip()
    if token:
        data = try_live_json_request(
            "https://recruit.zoho.com/recruit/v2/Candidates?per_page=25",
            headers={"Authorization": f"Zoho-oauthtoken {token}"},
        )
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            normalized = []
            for item in data["data"]:
                email = (item.get("Email") or "").strip().lower()
                if not email:
                    continue
                full_name = f"{item.get('First_Name', '')} {item.get('Last_Name', '')}".strip() or email
                skills_raw = item.get("Skill_Set") or ""
                skills = [s.strip() for s in str(skills_raw).split(",") if s.strip()]
                normalized.append({
                    "external_id": str(item.get("id", "")),
                    "full_name": full_name,
                    "email": email,
                    "summary": item.get("Current_Job_Title") or "Synced from Zoho Recruit",
                    "skills": skills,
                    "education": [],
                    "experience": [],
                })
            return {"provider": PROVIDER, "mode": "live", "candidates": normalized}

    return {"provider": PROVIDER, "mode": "sandbox", "candidates": list(_SANDBOX_CANDIDATES)}


def update_candidate_status(candidate_id: str, status: str, summary: str) -> dict[str, Any]:
    token = os.getenv("ZOHO_ACCESS_TOKEN", "").strip()
    if token and not str(candidate_id).startswith("zh-"):
        res = try_live_json_request(
            f"https://recruit.zoho.com/recruit/v2/Candidates/{candidate_id}",
            method="PUT",
            headers={"Authorization": f"Zoho-oauthtoken {token}"},
            payload={"data": [{"Candidate_Status": status, "Comments": summary[:500]}]},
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
