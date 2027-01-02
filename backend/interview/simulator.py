"""Interactive AI Interview Simulator session manager & PostgreSQL persistence."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.db import get_db_connection
from app.m4_store import log_candidate_activity
from ats.sync import (
    normalize_ats_provider,
    push_interview_status_to_ats,
    resolve_candidate_ats_provider,
)
from interview.db_store import ensure_milestone3_tables
from interview.evaluator import evaluate_answer, evaluate_mcq_answer
from interview.question_generator import (
    _normalize_difficulty,
    _resolve_role,
    clamp_question_count,
    generate_questions,
    normalize_question_type,
)
from interview.report import build_interview_report


def _validate_uuid(raw_id: str | None) -> str | None:
    if not raw_id:
        return None
    try:
        return str(uuid.UUID(str(raw_id)))
    except ValueError:
        return None


def _normalize_pregenerated_questions(
    questions: list[dict[str, Any]] | None,
    resolved_role: str,
    norm_diff: str,
    count: int,
) -> list[dict[str, Any]]:
    """Validate and preserve caller-provided generated questions up to count (1..10)."""
    if not questions:
        return []
    safe_count = clamp_question_count(count)
    cleaned: list[dict[str, Any]] = []
    for item in questions:
        if not isinstance(item, dict):
            continue
        q_text = str(item.get("question") or "").strip()
        if not q_text:
            continue
        cat = str(item.get("category") or item.get("topic") or "Technical").strip() or "Technical"
        concepts = [
            str(c).strip()
            for c in (item.get("expected_concepts") or [])
            if str(c).strip()
        ][:8]
        q_kind = normalize_question_type(item.get("question_type") or ("mcq" if item.get("options") else "open_ended"))
        entry: dict[str, Any] = {
            "id": len(cleaned) + 1,
            "question_type": "mcq" if q_kind == "mcq" else "open_ended",
            "question": q_text,
            "role": resolved_role,
            "difficulty": _normalize_difficulty(item.get("difficulty") or norm_diff),
            "category": cat,
            "topic": str(item.get("topic") or cat).strip() or cat,
            "expected_concepts": concepts,
        }
        if entry["question_type"] == "mcq" and isinstance(item.get("options"), dict):
            entry["options"] = {str(k).upper(): str(v) for k, v in item["options"].items()}
            entry["correct_option"] = str(item.get("correct_option") or "").strip().upper()
            entry["explanation"] = str(item.get("explanation") or "").strip()
        cleaned.append(entry)
        if len(cleaned) >= safe_count:
            break
    return cleaned


def start_session(
    candidate_id: str | None,
    candidate_name: str,
    candidate_email: str,
    role: str,
    difficulty: str = "Medium",
    skills: list[str] | None = None,
    count: int = 5,
    created_by: str | None = None,
    questions: list[dict[str, Any]] | None = None,
    engine: str | None = None,
    ats_provider: str | None = None,
    question_type: str = "open_ended",
) -> dict[str, Any]:
    """Create an active interview session using exact pre-generated questions or generating fresh ones."""
    ensure_milestone3_tables()
    safe_count = clamp_question_count(count)
    resolved_role = _resolve_role(role)
    norm_diff = _normalize_difficulty(difficulty)
    norm_qtype = normalize_question_type(question_type)
    provided = _normalize_pregenerated_questions(questions, resolved_role, norm_diff, safe_count)

    if provided:
        session_role = resolved_role
        session_diff = norm_diff
        session_questions = provided
        session_engine = (engine or "synced-generated").strip() or "synced-generated"
    else:
        generated = generate_questions(
            role=resolved_role,
            difficulty=norm_diff,
            skills=skills,
            count=safe_count,
            question_type=norm_qtype,
        )
        session_role = generated["role"]
        session_diff = generated["difficulty"]
        session_questions = generated["questions"]
        session_engine = generated["engine"]

    valid_cid = _validate_uuid(candidate_id)
    clean_email = (candidate_email or "").strip().lower()[:254]
    clean_ats = (ats_provider or "").strip().lower() or None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.interview_sessions (
                    candidate_id, candidate_name, candidate_email,
                    job_role, difficulty, status, questions, answers, ats_provider, created_by
                )
                VALUES (%s::uuid, %s, %s, %s, %s, 'in_progress', %s::jsonb, '[]'::jsonb, %s, %s)
                RETURNING id::text AS id, candidate_id::text AS candidate_id,
                          candidate_name, candidate_email, job_role, difficulty,
                          status, questions, answers, ats_provider, created_at
                """,
                (
                    valid_cid,
                    (candidate_name or "Candidate").strip()[:120],
                    clean_email,
                    session_role,
                    session_diff,
                    json.dumps(session_questions),
                    clean_ats,
                    created_by or "",
                ),
            )
            session = cur.fetchone()
        conn.commit()

    return {
        "session_id": session["id"],
        "candidate_id": session.get("candidate_id"),
        "candidate_name": session["candidate_name"],
        "candidate_email": session["candidate_email"],
        "job_role": session["job_role"],
        "difficulty": session["difficulty"],
        "status": session["status"],
        "ats_provider": session.get("ats_provider") or "",
        "engine": session_engine,
        "question_type": norm_qtype,
        "question_count": len(session["questions"] or []),
        "questions": session["questions"],
        "created_at": session["created_at"],
    }


def _load_session(session_id: str) -> dict[str, Any]:
    ensure_milestone3_tables()
    valid_sid = _validate_uuid(session_id)
    if not valid_sid:
        raise ValueError("Invalid interview session ID.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, candidate_id::text AS candidate_id,
                       candidate_name, candidate_email, job_role, difficulty,
                       status, questions, answers, ats_provider, created_at, completed_at
                FROM public.interview_sessions
                WHERE id = %s::uuid
                """,
                (valid_sid,),
            )
            row = cur.fetchone()
    if not row:
        raise LookupError("Interview session not found.")
    return row


def submit_answer(
    session_id: str,
    question_id: int,
    candidate_answer: str,
    acting_user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one answer in real time and persist it to the session."""
    session = _load_session(session_id)
    if acting_user and acting_user.get("role") not in {"admin", "hr_manager"}:
        if str(session.get("candidate_id") or "") != str(acting_user.get("id") or ""):
            raise PermissionError("You do not have access to this interview session.")

    if session["status"] == "completed":
        raise ValueError("This interview session has already been completed.")

    questions = list(session.get("questions") or [])
    target_q = next((q for q in questions if int(q.get("id", 0)) == int(question_id)), None)
    if not target_q:
        raise LookupError(f"Question {question_id} not found in session.")

    if target_q.get("question_type") == "mcq" or (target_q.get("options") and target_q.get("correct_option")):
        eval_result = evaluate_mcq_answer(candidate_answer=candidate_answer, question_obj=target_q)
    else:
        eval_result = evaluate_answer(
            question=target_q["question"],
            candidate_answer=candidate_answer,
            role=session["job_role"],
            expected_concepts=target_q.get("expected_concepts") or [],
        )

    entry = {
        "question_id": int(question_id),
        "answer": (candidate_answer or "").strip(),
        **eval_result,
    }

    answers = [a for a in (session.get("answers") or []) if int(a.get("question_id", 0)) != int(question_id)]
    answers.append(entry)
    answers.sort(key=lambda a: int(a.get("question_id", 0)))

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE public.interview_sessions SET answers = %s::jsonb WHERE id = %s::uuid",
                (json.dumps(answers), session["id"]),
            )
        conn.commit()

    return {
        "session_id": session["id"],
        "question_id": int(question_id),
        "evaluation": entry,
        "answered_count": len(answers),
        "total_questions": len(questions),
    }


def complete_session(
    session_id: str,
    ats_provider: str | None = None,
    acting_user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Finalize interview session, store Interview Report in PostgreSQL, and push ATS status update."""
    session = _load_session(session_id)
    if acting_user and acting_user.get("role") not in {"admin", "hr_manager"}:
        if str(session.get("candidate_id") or "") != str(acting_user.get("id") or ""):
            raise PermissionError("You do not have access to this interview session.")

    answers = list(session.get("answers") or [])
    candidate_skills: list[str] = []

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE public.interview_sessions
                SET status = 'completed',
                    completed_at = COALESCE(completed_at, now())
                WHERE id = %s::uuid
                RETURNING completed_at
                """,
                (session["id"],),
            )
            comp_row = cur.fetchone()
            session["completed_at"] = comp_row["completed_at"] if comp_row else None

            cand_cid = _validate_uuid(session.get("candidate_id"))
            cand_email = (session.get("candidate_email") or "").strip().lower()
            if cand_cid:
                cur.execute("SELECT skill_name FROM public.skills WHERE candidate_id = %s::uuid", (cand_cid,))
                candidate_skills = [str(r["skill_name"]) for r in cur.fetchall() if r.get("skill_name")]
            elif cand_email:
                cur.execute(
                    """
                    SELECT s.skill_name
                    FROM public.skills s
                    JOIN public.users u ON u.id = s.candidate_id
                    WHERE LOWER(u.email) = %s
                    """,
                    (cand_email,),
                )
                candidate_skills = [str(r["skill_name"]) for r in cur.fetchall() if r.get("skill_name")]
        conn.commit()

    report_draft = build_interview_report(session, answers)
    provider = resolve_candidate_ats_provider(
        session.get("candidate_email"),
        ats_provider or session.get("ats_provider"),
    )
    ats_target = session.get("candidate_email") or session.get("candidate_id") or session.get("candidate_name") or session["id"]
    ats_res = push_interview_status_to_ats(
        provider=provider,
        candidate_email_or_id=ats_target,
        interview_score=report_draft["Overall Score"],
        recommendation=report_draft["Recommendation"],
        candidate_name=report_draft["Candidate"],
        role=report_draft["Job Role"],
        skills=candidate_skills,
    )

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.interview_reports (
                    session_id, candidate_id, candidate_name, candidate_email,
                    job_role, difficulty, overall_score, technical_score,
                    clarity_score, completeness_score, recommendation,
                    matched_concepts, missing_concepts, question_breakdown,
                    ats_provider, ats_status
                )
                VALUES (
                    %s::uuid, %s::uuid, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s::jsonb, %s::jsonb, %s::jsonb,
                    %s, %s
                )
                ON CONFLICT (session_id) DO UPDATE
                SET overall_score = EXCLUDED.overall_score,
                    technical_score = EXCLUDED.technical_score,
                    clarity_score = EXCLUDED.clarity_score,
                    completeness_score = EXCLUDED.completeness_score,
                    recommendation = EXCLUDED.recommendation,
                    matched_concepts = EXCLUDED.matched_concepts,
                    missing_concepts = EXCLUDED.missing_concepts,
                    question_breakdown = EXCLUDED.question_breakdown,
                    ats_provider = EXCLUDED.ats_provider,
                    ats_status = EXCLUDED.ats_status
                RETURNING id::text AS id, created_at
                """,
                (
                    session["id"],
                    _validate_uuid(session.get("candidate_id")),
                    report_draft["Candidate"],
                    report_draft["candidate_email"],
                    report_draft["Job Role"],
                    report_draft["Difficulty"],
                    report_draft["Overall Score"],
                    report_draft["technical_score"],
                    report_draft["clarity_score"],
                    report_draft["completeness_score"],
                    report_draft["Recommendation"],
                    json.dumps(report_draft["matched_concepts"]),
                    json.dumps(report_draft["missing_concepts"]),
                    json.dumps(report_draft["question_breakdown"]),
                    ats_res.get("provider"),
                    ats_res.get("ats_status"),
                ),
            )
            saved = cur.fetchone()
            log_candidate_activity(
                cur=cur,
                candidate_id=_validate_uuid(session.get("candidate_id")),
                candidate_name=report_draft["Candidate"],
                candidate_email=report_draft["candidate_email"],
                event_type="interview_completed",
                action_label="Interview Completed",
                description=f"Completed {report_draft['Job Role']} interview ({report_draft['Overall Score']:.1f}% · {report_draft['Recommendation']})",
            )
        conn.commit()

    report_draft["report_id"] = saved["id"] if saved else ""
    report_draft["ats_update"] = ats_res
    if saved and saved.get("created_at"):
        report_draft["timestamp"] = str(saved["created_at"])
    return report_draft


def _format_report_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "report_id": row["id"],
        "session_id": row.get("session_id"),
        "candidate_id": row.get("candidate_id"),
        "Candidate": row["candidate_name"],
        "candidate_email": row.get("candidate_email") or "",
        "Job Role": row["job_role"],
        "Difficulty": row.get("difficulty") or "Medium",
        "Overall Score": float(row["overall_score"]),
        "final_score": float(row["overall_score"]),
        "technical_score": float(row.get("technical_score") or 0),
        "clarity_score": float(row.get("clarity_score") or 0),
        "completeness_score": float(row.get("completeness_score") or 0),
        "Recommendation": row["recommendation"],
        "recommendation": row["recommendation"],
        "matched_concepts": list(row.get("matched_concepts") or []),
        "missing_concepts": list(row.get("missing_concepts") or []),
        "question_breakdown": list(row.get("question_breakdown") or []),
        "ats_provider": row.get("ats_provider") or "",
        "ats_status": row.get("ats_status") or "",
        "timestamp": str(row["created_at"]),
    }


def list_reports(
    candidate_id: str | None = None,
    provider: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    ensure_milestone3_tables()
    safe_limit = max(1, min(200, int(limit or 50)))
    valid_cid = _validate_uuid(candidate_id)
    norm_prov = normalize_ats_provider(provider)

    where_clauses: list[str] = []
    params: list[Any] = []
    if valid_cid:
        where_clauses.append("r.candidate_id = %s::uuid")
        params.append(valid_cid)
    if norm_prov != "ALL":
        where_clauses.append("LOWER(COALESCE(NULLIF(r.ats_provider, ''), 'greenhouse')) = %s")
        params.append(norm_prov.lower())

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    params.append(safe_limit)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT r.id::text AS id, r.session_id::text AS session_id,
                       COALESCE(r.candidate_id::text, u.id::text) AS candidate_id,
                       r.candidate_name, r.candidate_email,
                       r.job_role, r.difficulty, r.overall_score, r.technical_score,
                       r.clarity_score, r.completeness_score, r.recommendation,
                       r.matched_concepts, r.missing_concepts, r.question_breakdown,
                       COALESCE(NULLIF(r.ats_provider, ''), 'greenhouse') AS ats_provider,
                       r.ats_status, r.created_at
                FROM public.interview_reports r
                LEFT JOIN public.users u
                  ON u.role = 'candidate'
                 AND (r.candidate_id = u.id OR (r.candidate_id IS NULL AND LOWER(r.candidate_email) = LOWER(u.email)))
                {where_sql}
                ORDER BY r.overall_score DESC, r.created_at DESC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = cur.fetchall()
    return [_format_report_row(r) for r in rows]


def get_interview_analytics(
    candidate_id: str | None = None,
    provider: str | None = None,
) -> dict[str, Any]:
    ensure_milestone3_tables()
    reports = list_reports(candidate_id=candidate_id, provider=provider, limit=200)
    total = len(reports)
    avg_score = round(sum(r["Overall Score"] for r in reports) / total, 1) if total else 0.0
    strong_hires = sum(1 for r in reports if r["Recommendation"] == "Strong Hire")
    hires = sum(1 for r in reports if r["Recommendation"] == "Hire")
    holds = sum(1 for r in reports if r["Recommendation"] == "Hold")
    ats_updates = sum(1 for r in reports if r.get("ats_status"))

    by_role: dict[str, list[float]] = {}
    for r in reports:
        by_role.setdefault(r["Job Role"], []).append(r["Overall Score"])

    role_breakdown = [
        {
            "role": role_name,
            "count": len(vals),
            "avg_score": round(sum(vals) / len(vals), 1),
        }
        for role_name, vals in sorted(by_role.items(), key=lambda item: len(item[1]), reverse=True)
    ]

    return {
        "total_interviews": total,
        "average_score": avg_score,
        "strong_hires": strong_hires,
        "hires": hires,
        "holds": holds,
        "ats_updates_sent": ats_updates,
        "role_breakdown": role_breakdown,
    }
