"""Milestone 4 FastAPI routes: AI Voice Screening (Whisper/SpeechRecognition + keyword & fluency scoring)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth import get_current_user, require_hr_or_admin
from app.db import get_db_connection
from app.m4_store import ensure_milestone4_tables, get_feature_flags, log_candidate_activity
from app.routes.matching import get_cached_candidate_score
from voice_screener import (
    DEFAULT_VOICE_KEYWORDS,
    SUPPORTED_AUDIO_EXTENSIONS,
    compute_final_score,
    evaluate_voice_answer,
    get_speech_service_health,
    parse_expected_keywords,
    transcribe_audio_bytes,
)

router = APIRouter(prefix="/api/voice", tags=["voice"])


def _resolve_candidate_and_resume_score(
    cur,
    candidate_id: str | None,
    candidate_email: str,
    candidate_name: str,
    explicit_resume_score: float | None,
) -> tuple[str | None, str, str, float]:
    clean_email = (candidate_email or "").strip().lower()
    clean_name = (candidate_name or "").strip()
    resolved_cid: str | None = None
    profile_completion = 0

    if candidate_id:
        try:
            valid_cid = str(uuid.UUID(str(candidate_id)))
            cur.execute(
                """
                SELECT u.id::text AS id, u.full_name, u.email, COALESCE(p.profile_completion, 0) AS profile_completion
                FROM public.users u
                LEFT JOIN public.profiles p ON p.id = u.id
                WHERE u.id = %s::uuid
                """,
                (valid_cid,),
            )
            row = cur.fetchone()
            if row:
                resolved_cid = row["id"]
                clean_name = clean_name or (row.get("full_name") or "")
                clean_email = clean_email or (row.get("email") or "").lower()
                profile_completion = int(row.get("profile_completion") or 0)
        except ValueError:
            pass

    if not resolved_cid and clean_email:
        cur.execute(
            """
            SELECT u.id::text AS id, u.full_name, u.email, COALESCE(p.profile_completion, 0) AS profile_completion
            FROM public.users u
            LEFT JOIN public.profiles p ON p.id = u.id
            WHERE LOWER(u.email) = %s
            LIMIT 1
            """,
            (clean_email,),
        )
        row = cur.fetchone()
        if row:
            resolved_cid = row["id"]
            clean_name = clean_name or (row.get("full_name") or "")
            profile_completion = int(row.get("profile_completion") or 0)

    if explicit_resume_score is not None:
        resume_score = max(0.0, min(100.0, float(explicit_resume_score)))
    else:
        cached = get_cached_candidate_score(resolved_cid) if resolved_cid else None
        if cached is not None:
            resume_score = float(cached)
        elif profile_completion > 0:
            resume_score = float(profile_completion)
        else:
            resume_score = 70.0

    final_name = clean_name or (clean_email.split("@")[0] if clean_email else "Voice Candidate")
    return resolved_cid, final_name, clean_email, round(resume_score, 1)


_VOICE_ROLE_PROMPTS = {
    "Data Scientist": {
        "prompt": "Walk through a machine learning or data science project you delivered, explaining how you handled Python data pipelines, feature engineering, model evaluation, and AWS or Docker deployment.",
        "keywords": ["Python", "SQL", "Machine Learning", "AWS", "Docker"],
    },
    "Backend Developer": {
        "prompt": "Describe how you design and scale a production Python FastAPI backend service with PostgreSQL, REST API error handling, and Docker container deployment.",
        "keywords": ["Python", "FastAPI", "PostgreSQL", "Docker", "REST API"],
    },
    "Cloud Engineer": {
        "prompt": "Explain how you architect fault-tolerant cloud infrastructure using AWS, Docker, Kubernetes, CI/CD automation, and monitoring.",
        "keywords": ["AWS", "Docker", "Kubernetes", "CI/CD"],
    },
    "AI Engineer": {
        "prompt": "Explain how you build and evaluate an LLM or NLP retrieval pipeline using Python, LangChain, transformers, vector search, and FastAPI.",
        "keywords": ["Python", "Transformers", "LangChain", "FastAPI", "NLP"],
    },
}


@router.get("/status")
def voice_feature_status(current_user: dict = Depends(get_current_user)):
    """Return non-sensitive Voice Screening feature flag status plus the signed-in candidate's own screening history."""
    ensure_milestone4_tables()
    flags = get_feature_flags()
    speech_health = get_speech_service_health(flags)
    enabled = bool(flags.get("voice_screening_enabled", True))

    payload: dict[str, Any] = {
        "voice_screening_enabled": enabled,
        "whisper_local_enabled": bool(flags.get("whisper_local_enabled", True)),
        "audio_storage_limit_mb": int(flags.get("audio_storage_limit_mb") or 15),
        "speech_service_status": speech_health["status"],
        "speech_active_mode": speech_health["active_mode"],
    }

    if current_user.get("role") == "candidate":
        cid = str(current_user["id"])
        cemail = (current_user.get("email") or "").strip().lower()
        assigned_role = "Backend Developer"
        my_rows: list[dict[str, Any]] = []
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT job_role FROM public.interview_reports
                    WHERE candidate_id = %s::uuid OR LOWER(candidate_email) = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (cid, cemail),
                )
                rep = cur.fetchone()
                if rep and rep.get("job_role"):
                    assigned_role = rep["job_role"]
                else:
                    cur.execute(
                        "SELECT skill_name FROM public.skills WHERE candidate_id = %s::uuid",
                        (cid,),
                    )
                    skills_lower = {str(r["skill_name"]).lower() for r in cur.fetchall() if r.get("skill_name")}
                    if {"machine learning", "pandas", "tensorflow", "pytorch", "scikit-learn"} & skills_lower:
                        assigned_role = "Data Scientist"
                    elif {"kubernetes", "aws", "ci/cd", "docker"} <= skills_lower:
                        assigned_role = "Cloud Engineer"
                    elif {"langchain", "transformers", "nlp"} & skills_lower:
                        assigned_role = "AI Engineer"

                cur.execute(
                    """
                    SELECT id::text AS id, job_role, expected_keywords, matched_keywords, missing_keywords,
                           transcript, word_count, fluency_bonus::float AS fluency_bonus,
                           voice_score::float AS voice_score, final_score::float AS final_score,
                           engine, created_at
                    FROM public.voice_screenings
                    WHERE candidate_id = %s::uuid
                       OR (COALESCE(%s, '') <> '' AND LOWER(candidate_email) = %s)
                    ORDER BY created_at DESC
                    LIMIT 20
                    """,
                    (cid, cemail, cemail),
                )
                my_rows = cur.fetchall()

        prompt_cfg = _VOICE_ROLE_PROMPTS.get(assigned_role)
        if not prompt_cfg:
            prompt_cfg = {
                "prompt": f"Describe your hands-on experience, key tools/technologies, and a challenging problem you solved as a {assigned_role}.",
                "keywords": list(DEFAULT_VOICE_KEYWORDS),
            }
        payload.update({
            "assigned_role": assigned_role,
            "prompt_question": prompt_cfg["prompt"],
            "expected_keywords": prompt_cfg["keywords"],
            "completed": len(my_rows) > 0,
            "my_screenings": my_rows,
        })

    return payload


@router.post("/screen")
async def screen_voice_candidate(
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """
    Transcribe uploaded WAV/WebM audio, score keyword coverage + fluency (>=25 words -> +10),
    compute Final Score = 0.6 * Resume Score + 0.4 * Voice Score, and persist in PostgreSQL.
    """
    ensure_milestone4_tables()
    flags = get_feature_flags()
    if not flags.get("voice_screening_enabled", True):
        raise HTTPException(
            status_code=503,
            detail="Voice screening is currently disabled by Administrator feature flags.",
        )

    content_type = (request.headers.get("content-type") or "").lower()

    candidate_id: str | None = None
    candidate_email = ""
    candidate_name = ""
    role = "General"
    expected_keywords_raw: list[str] | str = []
    explicit_resume_score: float | None = None
    transcript_override = ""
    transcript_hint = ""
    audio_bytes = b""
    filename = "recording.wav"

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        candidate_id = str(form.get("candidate_id") or "").strip() or None
        candidate_email = str(form.get("candidate_email") or "").strip()
        candidate_name = str(form.get("candidate_name") or "").strip()
        role = str(form.get("role") or "General").strip() or "General"
        expected_keywords_raw = str(form.get("expected_keywords") or "")
        transcript_override = str(form.get("transcript") or "").strip()
        transcript_hint = str(form.get("transcript_hint") or "").strip()

        raw_rs = str(form.get("resume_score") or "").strip()
        if raw_rs:
            try:
                explicit_resume_score = float(raw_rs)
            except ValueError:
                pass

        upload = form.get("file") or form.get("audio")
        if upload is not None and hasattr(upload, "read"):
            filename = getattr(upload, "filename", "") or "recording.wav"
            suffix = Path(filename).suffix.lower()
            if suffix and suffix not in SUPPORTED_AUDIO_EXTENSIONS:
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported audio format. Upload WAV, WEBM, MP3, M4A, OGG, or FLAC audio.",
                )
            audio_bytes = await upload.read()
    else:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        candidate_id = body.get("candidate_id")
        candidate_email = str(body.get("candidate_email") or "").strip()
        candidate_name = str(body.get("candidate_name") or "").strip()
        role = str(body.get("role") or "General").strip() or "General"
        expected_keywords_raw = body.get("expected_keywords") or []
        transcript_override = str(body.get("transcript") or "").strip()
        transcript_hint = str(body.get("transcript_hint") or "").strip()
        if body.get("resume_score") is not None:
            try:
                explicit_resume_score = float(body["resume_score"])
            except (TypeError, ValueError):
                pass

    if current_user.get("role") == "candidate":
        candidate_id = str(current_user["id"])
        candidate_email = str(current_user.get("email") or "").strip().lower()
        candidate_name = str(current_user.get("full_name") or "").strip()
        explicit_resume_score = None
    elif current_user.get("role") not in {"admin", "hr_manager"}:
        raise HTTPException(status_code=403, detail="Unauthorized role for voice screening.")

    max_bytes = int(flags.get("audio_storage_limit_mb") or 15) * 1024 * 1024
    if audio_bytes and len(audio_bytes) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Audio exceeds configured {flags.get('audio_storage_limit_mb', 15)} MB limit.",
        )

    if not audio_bytes and not transcript_override and not transcript_hint:
        raise HTTPException(
            status_code=400,
            detail="Provide a recorded/uploaded audio file (.mp3/.wav/.webm) or a transcript to evaluate.",
        )

    if transcript_override:
        transcript = transcript_override
        engine = "transcript-input"
    else:
        try:
            transcript, engine = transcribe_audio_bytes(
                audio_bytes=audio_bytes,
                filename=filename,
                transcript_hint=transcript_hint,
                allow_local_whisper=bool(flags.get("whisper_local_enabled", True)),
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    if role.lower() == "other":
        raise HTTPException(status_code=400, detail="Please specify a custom target role name.")

    keywords = parse_expected_keywords(expected_keywords_raw)
    if not keywords:
        preset_cfg = _VOICE_ROLE_PROMPTS.get(role)
        keywords = list(preset_cfg["keywords"]) if preset_cfg else list(DEFAULT_VOICE_KEYWORDS)
    eval_res = evaluate_voice_answer(transcript, keywords)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            resolved_cid, clean_name, clean_email, resume_score = _resolve_candidate_and_resume_score(
                cur,
                candidate_id=candidate_id,
                candidate_email=candidate_email,
                candidate_name=candidate_name,
                explicit_resume_score=explicit_resume_score,
            )
            final_score = compute_final_score(resume_score, eval_res["voice_score"])

            cur.execute(
                """
                INSERT INTO public.voice_screenings (
                    candidate_id, candidate_name, candidate_email, job_role,
                    expected_keywords, matched_keywords, missing_keywords,
                    transcript, word_count, fluency_bonus,
                    voice_score, resume_score, final_score, engine
                )
                VALUES (
                    %s::uuid, %s, %s, %s,
                    %s::jsonb, %s::jsonb, %s::jsonb,
                    %s, %s, %s,
                    %s, %s, %s, %s
                )
                RETURNING id::text AS id, created_at
                """,
                (
                    resolved_cid,
                    clean_name[:120],
                    clean_email[:254],
                    role[:120],
                    json.dumps(keywords),
                    json.dumps(eval_res["matched_keywords"]),
                    json.dumps(eval_res["missing_keywords"]),
                    eval_res["transcript"],
                    int(eval_res["word_count"]),
                    float(eval_res["fluency_bonus"]),
                    float(eval_res["voice_score"]),
                    float(resume_score),
                    float(final_score),
                    engine,
                ),
            )
            saved_row = cur.fetchone() or {}

            if resolved_cid:
                cur.execute(
                    """
                    UPDATE public.profiles
                    SET voice_score = %s,
                        voice_transcript = %s,
                        final_score = %s,
                        updated_at = now()
                    WHERE id = %s::uuid
                    """,
                    (float(eval_res["voice_score"]), eval_res["transcript"], float(final_score), resolved_cid),
                )
            elif clean_email:
                cur.execute(
                    """
                    UPDATE public.profiles
                    SET voice_score = %s,
                        voice_transcript = %s,
                        final_score = %s,
                        updated_at = now()
                    WHERE LOWER(email) = %s
                    """,
                    (float(eval_res["voice_score"]), eval_res["transcript"], float(final_score), clean_email),
                )
            log_candidate_activity(
                cur=cur,
                candidate_id=resolved_cid,
                candidate_name=clean_name,
                candidate_email=clean_email,
                event_type="voice_completed",
                action_label="Voice Screening",
                description=f"Completed voice screening for {role} ({eval_res['voice_score']:.1f}%)",
            )
        conn.commit()

    return {
        "status": "ok",
        "id": saved_row.get("id"),
        "candidate_id": resolved_cid,
        "candidate_name": clean_name,
        "candidate_email": clean_email,
        "role": role,
        "expected_keywords": keywords,
        "matched_keywords": eval_res["matched_keywords"],
        "missing_keywords": eval_res["missing_keywords"],
        "word_count": eval_res["word_count"],
        "fluency_bonus": eval_res["fluency_bonus"],
        "keyword_coverage_pct": eval_res["keyword_coverage_pct"],
        "transcript": eval_res["transcript"],
        "voice_score": eval_res["voice_score"],
        "resume_score": resume_score,
        "final_score": final_score,
        "formula": "Final Score = 0.6 * Resume Score + 0.4 * Voice Score",
        "engine": engine,
        "created_at": saved_row.get("created_at"),
    }


@router.get("/screenings")
def list_voice_screenings(
    limit: int = Query(default=30, ge=1, le=200),
    _staff: dict = Depends(require_hr_or_admin),
):
    ensure_milestone4_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT v.id::text AS id, v.candidate_id::text AS candidate_id,
                       COALESCE(NULLIF(TRIM(v.candidate_name), ''), u.full_name, 'Candidate') AS candidate_name,
                       COALESCE(NULLIF(TRIM(v.candidate_email), ''), u.email, '') AS candidate_email,
                       v.job_role,
                       v.job_role AS role,
                       COALESCE(v.expected_keywords, '[]'::jsonb) AS expected_keywords,
                       COALESCE(v.matched_keywords, '[]'::jsonb) AS matched_keywords,
                       COALESCE(v.missing_keywords, '[]'::jsonb) AS missing_keywords,
                       COALESCE(v.transcript, '') AS transcript,
                       COALESCE(v.word_count, 0) AS word_count,
                       v.fluency_bonus::float AS fluency_bonus,
                       v.voice_score::float AS voice_score,
                       v.resume_score::float AS resume_score,
                       v.final_score::float AS final_score,
                       v.engine,
                       NULL::text AS audio_url,
                       v.created_at,
                       (u.id IS NULL) AS is_orphaned
                FROM public.voice_screenings v
                LEFT JOIN public.users u
                  ON u.id = v.candidate_id
                  OR (COALESCE(v.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(v.candidate_email))
                ORDER BY v.created_at DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
    return {"screenings": rows}


@router.delete("/screenings/{screening_id}")
def delete_voice_screening(
    screening_id: str,
    _staff: dict = Depends(require_hr_or_admin),
):
    try:
        valid_id = str(uuid.UUID(screening_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid voice screening ID.") from exc
    ensure_milestone4_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM public.voice_screenings WHERE id = %s::uuid RETURNING id::text AS id", (valid_id,))
            deleted = cur.fetchone()
            if not deleted:
                raise HTTPException(status_code=404, detail="Voice screening record not found.")
        conn.commit()
    return {"status": "ok", "id": valid_id}
