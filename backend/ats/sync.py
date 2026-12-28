"""Unified Multi-ATS Candidate Synchronization & Post-Interview Status Updater."""

from __future__ import annotations

import json
import secrets
from typing import Any

from app.auth import hash_password
from app.db import get_db_connection
from ats import greenhouse, lever, workday, zoho
from matching.normalizer import normalize_skills

_PROVIDERS = {
    "greenhouse": greenhouse,
    "lever": lever,
    "zoho": zoho,
    "workday": workday,
}

SUPPORTED_PROVIDERS = list(_PROVIDERS.keys())

_PROVIDER_DISPLAY = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "zoho": "Zoho Recruit",
    "workday": "Workday",
}


def normalize_ats_provider(provider: str | None) -> str:
    """Normalize an ATS provider filter to ALL, GREENHOUSE, LEVER, ZOHO, or WORKDAY."""
    clean = (provider or "").strip().lower()
    if not clean or clean == "all":
        return "ALL"
    if clean == "zoho recruit":
        clean = "zoho"
    if clean in _PROVIDERS:
        return clean.upper()
    raise ValueError(f"Unsupported ATS provider '{provider}'. Choose greenhouse, lever, zoho, workday, or all.")


def _infer_candidate_role(cand: dict[str, Any]) -> str:
    exp = cand.get("experience") or []
    if isinstance(exp, list) and exp and isinstance(exp[0], dict):
        title = str(exp[0].get("job_title") or "").strip()
        if title:
            return title[:120]
    role = str(cand.get("role") or "").strip()
    if role:
        return role[:120]
    summary = str(cand.get("summary") or "").strip()
    if summary:
        return summary.split(".")[0][:80]
    return "Candidate"


def _log_ats_event(
    provider: str,
    action: str,
    candidate_name: str,
    candidate_email: str,
    status_pushed: str,
    result: str,
    mode: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.ats_sync_logs (
                    provider, action, candidate_name, candidate_email,
                    status_pushed, result, mode, details
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id::text AS id, provider, action, candidate_name, candidate_email,
                          status_pushed, result, mode, details, created_at
                """,
                (
                    provider,
                    action,
                    candidate_name,
                    candidate_email,
                    status_pushed,
                    result,
                    mode,
                    json.dumps(details or {}),
                ),
            )
            row = cur.fetchone()
        conn.commit()
    return row


def _upsert_candidate_sync_log(
    provider: str,
    candidate_name: str,
    candidate_email: str,
    status_pushed: str,
    result: str,
    mode: str,
    details: dict[str, Any] | None,
    was_new: bool,
) -> dict[str, Any] | None:
    """Insert new Imported sync row, or refresh timestamp/status on existing Candidate Sync row for (provider, email)."""
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    if was_new:
        return _log_ats_event(
            provider=provider,
            action="Candidate Sync",
            candidate_name=candidate_name,
            candidate_email=candidate_email,
            status_pushed=status_pushed,
            result=result,
            mode=mode,
            details=details,
        )

    clean_email = (candidate_email or "").strip().lower()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if clean_email:
                cur.execute(
                    """
                    SELECT id::text AS id
                    FROM public.ats_sync_logs
                    WHERE action = 'Candidate Sync'
                      AND LOWER(provider) = LOWER(%s)
                      AND LOWER(candidate_email) = %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                    """,
                    (provider, clean_email),
                )
            else:
                cur.execute(
                    """
                    SELECT id::text AS id
                    FROM public.ats_sync_logs
                    WHERE action = 'Candidate Sync'
                      AND LOWER(provider) = LOWER(%s)
                      AND LOWER(candidate_name) = LOWER(%s)
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                    """,
                    (provider, candidate_name),
                )
            existing = cur.fetchone()
            if existing:
                keep_id = existing["id"]
                cur.execute(
                    """
                    UPDATE public.ats_sync_logs
                    SET created_at = now(),
                        candidate_name = %s,
                        status_pushed = %s,
                        result = %s,
                        mode = %s,
                        details = %s::jsonb
                    WHERE id = %s::uuid
                    RETURNING id::text AS id, provider, action, candidate_name, candidate_email,
                              status_pushed, result, mode, details, created_at
                    """,
                    (candidate_name, status_pushed, result, mode, json.dumps(details or {}), keep_id),
                )
                row = cur.fetchone()
                if clean_email:
                    cur.execute(
                        """
                        DELETE FROM public.ats_sync_logs
                        WHERE action = 'Candidate Sync'
                          AND LOWER(provider) = LOWER(%s)
                          AND LOWER(candidate_email) = %s
                          AND id <> %s::uuid
                        """,
                        (provider, clean_email, keep_id),
                    )
                conn.commit()
                return row

    return _log_ats_event(
        provider=provider,
        action="Candidate Sync",
        candidate_name=candidate_name,
        candidate_email=candidate_email,
        status_pushed=status_pushed,
        result=result,
        mode=mode,
        details=details,
    )


def cleanup_duplicate_candidate_sync_logs() -> int:
    """Remove older duplicate Candidate Sync rows per (provider, email); keep all Post-Interview Status Update rows."""
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                DELETE FROM public.ats_sync_logs a
                USING (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY LOWER(provider), LOWER(COALESCE(NULLIF(candidate_email, ''), candidate_name))
                               ORDER BY created_at DESC, id DESC
                           ) AS rn
                    FROM public.ats_sync_logs
                    WHERE action = 'Candidate Sync'
                ) ranked
                WHERE a.id = ranked.id AND ranked.rn > 1
                """
            )
            deleted = cur.rowcount or 0
        conn.commit()
    return int(deleted)


_DEDUP_DONE = False


def _ensure_sync_logs_deduped() -> None:
    global _DEDUP_DONE
    if _DEDUP_DONE:
        return
    try:
        cleanup_duplicate_candidate_sync_logs()
        _DEDUP_DONE = True
    except Exception:
        pass


def resolve_candidate_ats_provider(candidate_email: str | None, explicit_provider: str | None = None) -> str:
    """Resolve explicit ATS provider, originating ATS provider from sync logs, or default to greenhouse."""
    clean_explicit = (explicit_provider or "").strip().lower()
    if clean_explicit == "zoho recruit":
        clean_explicit = "zoho"
    if clean_explicit in _PROVIDERS:
        return clean_explicit

    clean_email = (candidate_email or "").strip().lower()
    if clean_email:
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT LOWER(provider) AS provider
                        FROM public.ats_sync_logs
                        WHERE LOWER(candidate_email) = %s
                          AND action = 'Candidate Sync'
                        ORDER BY created_at DESC
                        LIMIT 1
                        """,
                        (clean_email,),
                    )
                    row = cur.fetchone()
                    if row and row.get("provider") in _PROVIDERS:
                        return str(row["provider"])
        except Exception:
            pass
    return "greenhouse"


def list_ats_providers() -> list[dict[str, Any]]:
    """Return status, mode, and total ATS event counts (syncs + post-interview updates) per connector."""
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    _ensure_sync_logs_deduped()
    counts: dict[str, int] = {p: 0 for p in SUPPORTED_PROVIDERS}
    sync_counts: dict[str, int] = {p: 0 for p in SUPPORTED_PROVIDERS}
    interview_counts: dict[str, int] = {p: 0 for p in SUPPORTED_PROVIDERS}
    last_sync: dict[str, Any] = {}
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT LOWER(provider) AS provider,
                           COUNT(*) AS total_events,
                           COUNT(*) FILTER (WHERE action = 'Candidate Sync') AS sync_events,
                           COUNT(*) FILTER (WHERE action = 'Post-Interview Status Update') AS interview_events,
                           MAX(created_at) AS last_activity
                    FROM public.ats_sync_logs
                    GROUP BY LOWER(provider)
                    """
                )
                for row in cur.fetchall():
                    p = row["provider"]
                    if p in counts:
                        counts[p] = int(row.get("total_events") or 0)
                        sync_counts[p] = int(row.get("sync_events") or 0)
                        interview_counts[p] = int(row.get("interview_events") or 0)
                        last_sync[p] = row.get("last_activity")
    except Exception:
        pass

    providers = []
    for key, mod in _PROVIDERS.items():
        live = mod.is_live_configured()
        providers.append({
            "provider": key,
            "display_name": _PROVIDER_DISPLAY[key],
            "mode": "Live API" if live else "Sandbox Ready",
            "is_live": live,
            "synced_count": counts.get(key, 0),
            "candidate_sync_count": sync_counts.get(key, 0),
            "interview_update_count": interview_counts.get(key, 0),
            "last_activity": last_sync.get(key),
        })
    return providers


def _upsert_candidate_without_duplication(cur, cand: dict[str, Any]) -> bool:
    """Insert ATS candidate into Recruitment Copilot only if email does not already exist; returns True if newly created."""
    email = (cand.get("email") or "").strip().lower()
    if not email:
        return False

    cur.execute("SELECT id::text AS id FROM public.users WHERE lower(email) = lower(%s) LIMIT 1", (email,))
    existing = cur.fetchone()
    if existing:
        return False

    full_name = (cand.get("full_name") or email.split("@")[0]).strip()[:120]
    pw_hash = hash_password(secrets.token_urlsafe(16))

    cur.execute(
        """
        INSERT INTO public.users (full_name, email, password_hash, role)
        VALUES (%s, %s, %s, 'candidate')
        RETURNING id::text AS id
        """,
        (full_name, email, pw_hash),
    )
    user_id = cur.fetchone()["id"]

    skills = normalize_skills(cand.get("skills") or [])
    edu = cand.get("education") or []
    exp = cand.get("experience") or []
    summary = (cand.get("summary") or "").strip() or None

    completion = 15
    if summary:
        completion += 15
    if cand.get("phone"):
        completion += 10
    if cand.get("location"):
        completion += 10
    if skills:
        completion += 15
    if edu:
        completion += 15
    if exp:
        completion += 15
    completion = min(100, completion)

    cur.execute(
        """
        INSERT INTO public.profiles (id, full_name, email, phone, location, summary, role, profile_completion)
        VALUES (%s::uuid, %s, %s, %s, %s, %s, 'candidate', %s)
        ON CONFLICT (id) DO UPDATE
        SET full_name = EXCLUDED.full_name,
            phone = COALESCE(NULLIF(public.profiles.phone, ''), EXCLUDED.phone),
            location = COALESCE(NULLIF(public.profiles.location, ''), EXCLUDED.location),
            summary = COALESCE(NULLIF(public.profiles.summary, ''), EXCLUDED.summary),
            profile_completion = GREATEST(public.profiles.profile_completion, EXCLUDED.profile_completion),
            updated_at = now()
        """,
        (user_id, full_name, email, cand.get("phone"), cand.get("location"), summary, completion),
    )

    for sk in skills:
        cur.execute(
            """
            INSERT INTO public.skills (candidate_id, skill_name, skill_type)
            VALUES (%s::uuid, %s, 'technical')
            ON CONFLICT (candidate_id, skill_name) DO NOTHING
            """,
            (user_id, sk),
        )

    for item in edu:
        if isinstance(item, dict):
            cur.execute(
                """
                INSERT INTO public.education (candidate_id, degree, institution, graduation_year)
                VALUES (%s::uuid, %s, %s, %s)
                """,
                (user_id, item.get("degree"), item.get("institution"), item.get("graduation_year")),
            )

    for item in exp:
        if isinstance(item, dict):
            cur.execute(
                """
                INSERT INTO public.experience (candidate_id, job_title, company, start_date, end_date, description)
                VALUES (%s::uuid, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    item.get("job_title"),
                    item.get("company"),
                    item.get("start_date"),
                    item.get("end_date"),
                    item.get("description"),
                ),
            )
    return True


def sync_ats_candidates(provider: str) -> dict[str, Any]:
    """Synchronize candidates from one ATS provider or 'all' without duplicating existing emails."""
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    target = (provider or "").strip().lower()
    if target == "all":
        targets = list(SUPPORTED_PROVIDERS)
    elif target in _PROVIDERS:
        targets = [target]
    else:
        raise ValueError(f"Unsupported ATS provider '{provider}'. Choose greenhouse, lever, zoho, workday, or all.")

    summary_by_provider: list[dict[str, Any]] = []
    synced_candidates: list[dict[str, Any]] = []
    total_fetched = 0
    total_imported = 0
    total_skipped = 0

    for prov in targets:
        mod = _PROVIDERS[prov]
        fetched = mod.fetch_candidates()
        mode = fetched.get("mode", "sandbox")
        candidates = fetched.get("candidates") or []

        imported = 0
        skipped = 0
        per_candidate_status: list[tuple[dict[str, Any], bool]] = []

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                for cand in candidates:
                    created = _upsert_candidate_without_duplication(cur, cand)
                    if created:
                        imported += 1
                    else:
                        skipped += 1
                    per_candidate_status.append((cand, created))
            conn.commit()

        for cand, was_new in per_candidate_status:
            cand_status = "Imported" if was_new else "Already Synced"
            cand_role = _infer_candidate_role(cand)
            cand_skills = normalize_skills(cand.get("skills") or [])
            log_row = _upsert_candidate_sync_log(
                provider=prov,
                candidate_name=cand.get("full_name") or "",
                candidate_email=cand.get("email") or "",
                status_pushed=cand_status,
                result="success",
                mode=mode,
                details={
                    "external_id": cand.get("external_id"),
                    "role": cand_role,
                    "skills": cand_skills,
                    "imported": 1 if was_new else 0,
                    "skipped": 0 if was_new else 1,
                },
                was_new=was_new,
            )
            synced_candidates.append({
                "name": cand.get("full_name") or "",
                "email": cand.get("email") or "",
                "role": cand_role,
                "skills": cand_skills,
                "provider": prov.upper(),
                "status": cand_status,
                "mode": mode,
                "external_id": cand.get("external_id") or "",
                "synced_at": str(log_row["created_at"]) if log_row and log_row.get("created_at") else "",
            })

        total_fetched += len(candidates)
        total_imported += imported
        total_skipped += skipped
        summary_by_provider.append({
            "provider": prov,
            "display_name": _PROVIDER_DISPLAY[prov],
            "mode": mode,
            "fetched": len(candidates),
            "imported": imported,
            "skipped_duplicates": skipped,
        })

    return {
        "status": "ok",
        "provider": target,
        "active_filter": "ALL" if target == "all" else target.upper(),
        "total_fetched": total_fetched,
        "total_imported": total_imported,
        "total_skipped_duplicates": total_skipped,
        "providers": summary_by_provider,
        "synced_candidates": synced_candidates,
    }


def _map_recommendation_to_ats_status(recommendation: str, score: float | None = None) -> str:
    if score is not None:
        if float(score) >= 70.0:
            return "Selected / Interview Passed - Next Round"
        return "Hold / Rejected - Skill Review"
    rec = (recommendation or "").strip().lower()
    if "strong hire" in rec or "hire" in rec or "select" in rec:
        return "Selected / Interview Passed - Next Round"
    return "Hold / Rejected - Skill Review"


def push_interview_status_to_ats(
    provider: str,
    candidate_email_or_id: str,
    interview_score: float,
    recommendation: str,
    candidate_name: str = "",
    role: str = "",
    skills: list[str] | None = None,
) -> dict[str, Any]:
    """Push post-interview status and score summary to the selected ATS provider and audit log."""
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    prov = (provider or "greenhouse").strip().lower()
    if prov not in _PROVIDERS:
        prov = "greenhouse"

    mod = _PROVIDERS[prov]
    ats_status = _map_recommendation_to_ats_status(recommendation, score=interview_score)
    summary = (
        f"AI Interview Score: {round(float(interview_score), 1)}% | "
        f"Recommendation: {recommendation}"
        + (f" | Role: {role}" if role else "")
    )
    res = mod.update_candidate_status(candidate_email_or_id, ats_status, summary)
    mode = res.get("mode", "sandbox")
    log_result = f"success - {mode}" if res.get("updated") else f"failed - {mode}"

    norm_skills = normalize_skills(skills or [])
    log_row = _log_ats_event(
        provider=prov,
        action="Post-Interview Status Update",
        candidate_name=candidate_name or candidate_email_or_id,
        candidate_email=candidate_email_or_id if "@" in str(candidate_email_or_id) else "",
        status_pushed=ats_status,
        result=log_result,
        mode=mode,
        details={
            "score": round(float(interview_score), 1),
            "recommendation": recommendation,
            "role": role,
            "skills": norm_skills,
        },
    )
    return {
        "status": "ok",
        "provider": prov,
        "ats_status": ats_status,
        "result": log_result,
        "mode": mode,
        "log": log_row,
    }


def fetch_ats_logs(limit: int = 50, provider: str | None = None) -> list[dict[str, Any]]:
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    _ensure_sync_logs_deduped()
    safe_limit = max(1, min(200, int(limit or 50)))
    norm_prov = normalize_ats_provider(provider)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if norm_prov != "ALL":
                cur.execute(
                    """
                    SELECT l.id::text AS id, l.provider, l.action, l.candidate_name, l.candidate_email,
                           l.status_pushed, l.result, l.mode, l.details, l.created_at,
                           NOT EXISTS (
                               SELECT 1 FROM public.users u
                               WHERE COALESCE(l.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(l.candidate_email)
                           ) AS is_orphaned
                    FROM public.ats_sync_logs l
                    WHERE LOWER(l.provider) = %s
                    ORDER BY l.created_at DESC
                    LIMIT %s
                    """,
                    (norm_prov.lower(), safe_limit),
                )
            else:
                cur.execute(
                    """
                    SELECT l.id::text AS id, l.provider, l.action, l.candidate_name, l.candidate_email,
                           l.status_pushed, l.result, l.mode, l.details, l.created_at,
                           NOT EXISTS (
                               SELECT 1 FROM public.users u
                               WHERE COALESCE(l.candidate_email, '') <> '' AND LOWER(u.email) = LOWER(l.candidate_email)
                           ) AS is_orphaned
                    FROM public.ats_sync_logs l
                    ORDER BY l.created_at DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
            return cur.fetchall()


def fetch_synced_candidates(provider: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """Return deduplicated ATS & interviewed candidates ordered by most recent ATS activity, filtered by provider if given."""
    from interview.db_store import ensure_milestone3_tables
    ensure_milestone3_tables()
    safe_limit = max(1, min(200, int(limit or 100)))
    norm_prov = normalize_ats_provider(provider)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if norm_prov != "ALL":
                cur.execute(
                    """
                    SELECT provider, action, candidate_name, candidate_email, status_pushed, mode, details, created_at
                    FROM public.ats_sync_logs
                    WHERE action IN ('Candidate Sync', 'Post-Interview Status Update')
                      AND LOWER(provider) = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (norm_prov.lower(), safe_limit * 4),
                )
            else:
                cur.execute(
                    """
                    SELECT provider, action, candidate_name, candidate_email, status_pushed, mode, details, created_at
                    FROM public.ats_sync_logs
                    WHERE action IN ('Candidate Sync', 'Post-Interview Status Update')
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (safe_limit * 4,),
                )
            rows = cur.fetchall()

            # Also include any interview_reports entries so direct mock/live interview candidates always appear
            if norm_prov != "ALL":
                cur.execute(
                    """
                    SELECT COALESCE(NULLIF(ats_provider, ''), 'greenhouse') AS provider,
                           candidate_name, candidate_email, job_role,
                           COALESCE(NULLIF(ats_status, ''), recommendation) AS status_pushed,
                           created_at
                    FROM public.interview_reports
                    WHERE LOWER(COALESCE(NULLIF(ats_provider, ''), 'greenhouse')) = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (norm_prov.lower(), safe_limit * 2),
                )
            else:
                cur.execute(
                    """
                    SELECT COALESCE(NULLIF(ats_provider, ''), 'greenhouse') AS provider,
                           candidate_name, candidate_email, job_role,
                           COALESCE(NULLIF(ats_status, ''), recommendation) AS status_pushed,
                           created_at
                    FROM public.interview_reports
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (safe_limit * 2,),
                )
            report_rows = cur.fetchall()

            # Hydrate registered candidate skills & IDs by email for rich display in ATS pipeline
            cur.execute(
                """
                SELECT u.id::text AS id, LOWER(u.email) AS email,
                       COALESCE(array_agg(s.skill_name) FILTER (WHERE s.skill_name IS NOT NULL), ARRAY[]::text[]) AS skills
                FROM public.users u
                LEFT JOIN public.skills s ON s.candidate_id = u.id
                WHERE u.role = 'candidate'
                GROUP BY u.id, LOWER(u.email)
                """
            )
            user_meta_by_email: dict[str, dict[str, Any]] = {
                str(u["email"]): {
                    "candidate_id": u["id"],
                    "skills": normalize_skills(list(u.get("skills") or [])),
                }
                for u in cur.fetchall()
                if u.get("email")
            }

    # Backfill role/skills cleanly from connector definitions for older log rows missing details metadata
    connector_meta: dict[tuple[str, str], dict[str, Any]] = {}
    for prov_key, mod in _PROVIDERS.items():
        try:
            for item in (mod.fetch_candidates().get("candidates") or []):
                em = (item.get("email") or "").strip().lower()
                if em:
                    connector_meta[(prov_key.upper(), em)] = {
                        "role": _infer_candidate_role(item),
                        "skills": normalize_skills(item.get("skills") or []),
                    }
        except Exception:
            pass

    combined: list[dict[str, Any]] = list(rows)
    for rr in report_rows:
        combined.append({
            "provider": rr.get("provider") or "greenhouse",
            "action": "Post-Interview Status Update",
            "candidate_name": rr.get("candidate_name") or "",
            "candidate_email": rr.get("candidate_email") or "",
            "status_pushed": rr.get("status_pushed") or "Interview Completed",
            "mode": "sandbox",
            "details": {"role": rr.get("job_role") or "Candidate"},
            "created_at": rr.get("created_at"),
        })
    combined.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in combined:
        prov_upper = str(row.get("provider") or "").strip().upper()
        email = str(row.get("candidate_email") or "").strip().lower()
        name = str(row.get("candidate_name") or "").strip()
        dedup_key = email if email else f"{prov_upper}:{name.lower()}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        details = row.get("details") if isinstance(row.get("details"), dict) else {}
        fallback = connector_meta.get((prov_upper, email), {})
        db_user = user_meta_by_email.get(email, {})
        role = str(details.get("role") or fallback.get("role") or "Candidate")
        skills = list(details.get("skills") or db_user.get("skills") or fallback.get("skills") or [])

        out.append({
            "candidate_id": db_user.get("candidate_id"),
            "name": name or email,
            "email": email,
            "role": role,
            "skills": skills,
            "provider": prov_upper,
            "status": row.get("status_pushed") or "Synced",
            "source_action": row.get("action") or "Candidate Sync",
            "mode": row.get("mode") or "sandbox",
            "synced_at": str(row["created_at"]) if row.get("created_at") else "",
        })
        if len(out) >= safe_limit:
            break
    return out


def export_ats_status_report(provider: str | None = None, limit: int = 100) -> dict[str, Any]:
    """Build a structured JSON status export across ATS connectors, synced candidates, and audit logs."""
    active_filter = normalize_ats_provider(provider)
    return {
        "status": "ok",
        "active_filter": active_filter,
        "providers": list_ats_providers(),
        "synced_candidates": fetch_synced_candidates(provider=active_filter, limit=limit),
        "logs": fetch_ats_logs(limit=limit, provider=active_filter),
    }
