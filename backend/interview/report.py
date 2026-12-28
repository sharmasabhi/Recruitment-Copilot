"""Structured Interview Report builder for Milestone 3."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _recommendation_for_score(score: float) -> str:
    if score >= 80.0:
        return "Strong Hire"
    if score >= 70.0:
        return "Hire"
    return "Hold"


def build_interview_report(
    session: dict[str, Any],
    evaluations: list[dict[str, Any]],
    ats_update: dict[str, Any] | None = None,
    report_id: str | None = None,
) -> dict[str, Any]:
    """Compile evaluated answers into a structured Interview Report."""
    questions = session.get("questions") or []
    total_q = max(len(questions), len(evaluations), 1)

    eval_by_qid = {int(e.get("question_id", 0)): e for e in evaluations if e.get("question_id") is not None}

    breakdown: list[dict[str, Any]] = []
    matched_all: list[str] = []
    missing_all: list[str] = []
    seen_m: set[str] = set()
    seen_x: set[str] = set()

    scores: list[float] = []
    tech_scores: list[float] = []
    clarity_scores: list[float] = []
    comp_scores: list[float] = []

    for q in questions:
        qid = int(q.get("id", 0))
        ev = eval_by_qid.get(qid)
        if ev:
            s = float(ev.get("score") or 0.0)
            t = float(ev.get("technical_accuracy") or 0.0)
            c = float(ev.get("clarity") or 0.0)
            cp = float(ev.get("completeness") or 0.0)
            m_list = list(ev.get("matched_concepts") or [])
            x_list = list(ev.get("missing_concepts") or [])
            ans_text = ev.get("answer") or ""
            fb = ev.get("feedback") or ""
        else:
            s = t = c = cp = 0.0
            m_list = []
            x_list = list(q.get("expected_concepts") or [])
            ans_text = ""
            fb = "Question was not answered during this session."

        scores.append(s)
        tech_scores.append(t)
        clarity_scores.append(c)
        comp_scores.append(cp)

        for item in m_list:
            if item.lower() not in seen_m:
                seen_m.add(item.lower())
                matched_all.append(item)
        for item in x_list:
            if item.lower() not in seen_x and item.lower() not in seen_m:
                seen_x.add(item.lower())
                missing_all.append(item)

        entry_item = {
            "question_id": qid,
            "question_type": q.get("question_type") or (ev or {}).get("question_type") or "open_ended",
            "question": q.get("question") or "",
            "category": q.get("category") or "Technical",
            "answer": ans_text,
            "score": round(s, 1),
            "technical_accuracy": round(t, 1),
            "clarity": round(c, 1),
            "completeness": round(cp, 1),
            "matched_concepts": m_list,
            "missing_concepts": x_list,
            "feedback": fb,
        }
        if entry_item["question_type"] == "mcq":
            entry_item["selected_option"] = (ev or {}).get("selected_option") or (ans_text.strip().upper() or None)
            entry_item["correct_option"] = q.get("correct_option") or (ev or {}).get("correct_option")
            entry_item["is_correct"] = bool((ev or {}).get("is_correct"))
            entry_item["explanation"] = q.get("explanation") or (ev or {}).get("explanation") or ""
        breakdown.append(entry_item)

    overall_score = round(sum(scores) / total_q, 1) if scores else 0.0
    tech_avg = round(sum(tech_scores) / total_q, 1) if tech_scores else 0.0
    clarity_avg = round(sum(clarity_scores) / total_q, 1) if clarity_scores else 0.0
    comp_avg = round(sum(comp_scores) / total_q, 1) if comp_scores else 0.0
    recommendation = _recommendation_for_score(overall_score)
    timestamp = session.get("completed_at") or datetime.now(timezone.utc).isoformat()

    return {
        "report_id": report_id or "",
        "session_id": str(session.get("id") or ""),
        "candidate_id": str(session.get("candidate_id") or "") or None,
        "Candidate": session.get("candidate_name") or "Candidate",
        "candidate_email": session.get("candidate_email") or "",
        "Job Role": session.get("job_role") or "Data Scientist",
        "Difficulty": session.get("difficulty") or "Medium",
        "Overall Score": overall_score,
        "final_score": overall_score,
        "technical_score": tech_avg,
        "clarity_score": clarity_avg,
        "completeness_score": comp_avg,
        "Recommendation": recommendation,
        "recommendation": recommendation,
        "matched_concepts": matched_all,
        "missing_concepts": missing_all,
        "question_breakdown": breakdown,
        "ats_update": ats_update,
        "timestamp": str(timestamp),
    }
