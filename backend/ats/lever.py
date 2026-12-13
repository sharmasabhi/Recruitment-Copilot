"""Lever API connector with realistic sandbox fallback."""

from __future__ import annotations

import os
from typing import Any

from ats._base import try_live_json_request

PROVIDER = "lever"

_SANDBOX_CANDIDATES: list[dict[str, Any]] = [
    {
        "external_id": "lv-2011",
        "full_name": "Priya Nair",
        "email": "priya.nair@lever-demo.io",
        "phone": "+1-555-420-2011",
        "location": "New York, NY",
        "summary": "AI Engineer building RAG pipelines, sentence embeddings, and LLM evaluation suites.",
        "skills": ["Python", "Large Language Models", "FAISS", "LangChain", "FastAPI", "Docker", "AWS"],
        "education": [{"degree": "M.S. in Artificial Intelligence", "institution": "NYU", "graduation_year": 2022}],
        "experience": [{"job_title": "AI Engineer", "company": "SynthMind", "start_date": "2022", "end_date": "Present", "description": "Architected multi-agent RAG workflows and semantic caching."}],
    },
    {
        "external_id": "lv-2012",
        "full_name": "Daniel Brooks",
        "email": "daniel.brooks@lever-demo.io",
        "phone": "+1-555-420-2012",
        "location": "Chicago, IL",
        "summary": "Business Analyst experienced in SQL analytics, Power BI dashboards, and funnel KPIs.",
        "skills": ["SQL", "Power BI", "Tableau", "Excel", "Data Analysis", "Statistics"],
        "education": [{"degree": "B.A. in Economics & Analytics", "institution": "University of Illinois", "graduation_year": 2021}],
        "experience": [{"job_title": "Senior Business Analyst", "company": "FinPulse", "start_date": "2021", "end_date": "Present", "description": "Owned executive KPI scorecards and cohort analysis."}],
    },
]


def is_live_configured() -> bool:
    return bool(os.getenv("LEVER_API_KEY", "").strip())


def fetch_candidates() -> dict[str, Any]:
    api_key = os.getenv("LEVER_API_KEY", "").strip()
    if api_key:
        data = try_live_json_request("https://api.lever.co/v1/opportunities?limit=25", basic_user=api_key)
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            normalized = []
            for item in data["data"]:
                emails = item.get("emails") or []
                email = emails[0] if emails else ""
                if not email:
                    continue
                normalized.append({
                    "external_id": str(item.get("id", "")),
                    "full_name": item.get("name") or email,
                    "email": str(email).lower(),
                    "summary": item.get("headline") or "Synced from Lever API",
                    "skills": [str(t) for t in (item.get("tags") or []) if str(t).strip()],
                    "education": [],
                    "experience": [],
                })
            return {"provider": PROVIDER, "mode": "live", "candidates": normalized}

    return {"provider": PROVIDER, "mode": "sandbox", "candidates": list(_SANDBOX_CANDIDATES)}


def update_candidate_status(candidate_id: str, status: str, summary: str) -> dict[str, Any]:
    api_key = os.getenv("LEVER_API_KEY", "").strip()
    if api_key and str(candidate_id).startswith("lv-") is False:
        res = try_live_json_request(
            f"https://api.lever.co/v1/opportunities/{candidate_id}/notes",
            method="POST",
            basic_user=api_key,
            payload={"value": f"[{status}] {summary}"},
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
