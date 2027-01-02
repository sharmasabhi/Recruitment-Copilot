"""PostgreSQL schema auto-initialization & governance settings helpers for Milestone 4."""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from app.db import get_db_connection

logger = logging.getLogger(__name__)

_INIT_LOCK = threading.Lock()
_M4_TABLES_ENSURED = False

DEFAULT_VOICE_FLAGS: dict[str, Any] = {
    "voice_screening_enabled": True,
    "whisper_local_enabled": True,
    "audio_storage_limit_mb": 15,
    "audio_retention_days": 30,
}

_FLAGS_LOCK = threading.Lock()
_FALLBACK_FLAGS: dict[str, Any] = dict(DEFAULT_VOICE_FLAGS)

_DDL_M4 = """
alter table public.users add column if not exists is_active boolean not null default true;
alter table public.users add column if not exists last_active_at timestamptz;
alter table public.resumes add column if not exists parse_duration_ms integer;
alter table public.profiles add column if not exists voice_score numeric(5,2);
alter table public.profiles add column if not exists voice_transcript text;
alter table public.profiles add column if not exists final_score numeric(5,2);

create table if not exists public.voice_screenings (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid references public.users(id) on delete set null,
  candidate_name text not null default '',
  candidate_email text not null default '',
  job_role text not null default '',
  expected_keywords jsonb not null default '[]'::jsonb,
  matched_keywords jsonb not null default '[]'::jsonb,
  missing_keywords jsonb not null default '[]'::jsonb,
  transcript text not null default '',
  word_count integer not null default 0,
  fluency_bonus numeric(5,2) not null default 0,
  voice_score numeric(5,2) not null default 0,
  resume_score numeric(5,2) not null default 0,
  final_score numeric(5,2) not null default 0,
  engine text not null default 'fallback',
  created_at timestamptz not null default now()
);

create index if not exists idx_voice_screenings_candidate on public.voice_screenings(candidate_id);
create index if not exists idx_voice_screenings_email on public.voice_screenings(lower(candidate_email));
create index if not exists idx_voice_screenings_created on public.voice_screenings(created_at desc);

create table if not exists public.feedback_uat (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references public.users(id) on delete set null,
  user_email text not null default '',
  user_role text not null default 'hr_manager',
  rating integer not null check (rating between 1 and 5),
  comment text not null default '',
  module text not null default 'Overall Platform',
  created_at timestamptz not null default now()
);

create index if not exists idx_feedback_uat_created on public.feedback_uat(created_at desc);

create table if not exists public.candidate_activity_logs (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid references public.users(id) on delete set null,
  candidate_name text not null default '',
  candidate_email text not null default '',
  event_type text not null,
  action_label text not null,
  description text not null default '',
  created_at timestamptz not null default now()
);

create index if not exists idx_candidate_activity_created on public.candidate_activity_logs(created_at desc);

create table if not exists public.system_settings (
  key text primary key,
  value jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);

create table if not exists public.password_reset_tokens (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  email text not null,
  token_hash text not null,
  expires_at timestamptz not null,
  used_at timestamptz,
  created_at timestamptz not null default now()
);

create index if not exists idx_password_reset_email on public.password_reset_tokens(lower(email), created_at desc);
"""


def ensure_milestone4_tables(force: bool = False) -> bool:
    """Create Milestone 4 PostgreSQL tables & columns if missing; safe to call repeatedly."""
    global _M4_TABLES_ENSURED
    if _M4_TABLES_ENSURED and not force:
        return True

    with _INIT_LOCK:
        if _M4_TABLES_ENSURED and not force:
            return True
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_DDL_M4)
                conn.commit()
            _M4_TABLES_ENSURED = True
            return True
        except Exception as exc:
            logger.warning("Milestone 4 table initialization deferred: %s", exc)
            return False


def _sanitize_flags(raw: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(DEFAULT_VOICE_FLAGS)
    if isinstance(raw, dict):
        if "voice_screening_enabled" in raw and raw["voice_screening_enabled"] is not None:
            merged["voice_screening_enabled"] = bool(raw["voice_screening_enabled"])
        if "whisper_local_enabled" in raw and raw["whisper_local_enabled"] is not None:
            merged["whisper_local_enabled"] = bool(raw["whisper_local_enabled"])
        if "audio_storage_limit_mb" in raw and raw["audio_storage_limit_mb"] is not None:
            try:
                merged["audio_storage_limit_mb"] = max(1, min(100, int(raw["audio_storage_limit_mb"])))
            except (TypeError, ValueError):
                pass
        if "audio_retention_days" in raw and raw["audio_retention_days"] is not None:
            try:
                merged["audio_retention_days"] = max(1, min(365, int(raw["audio_retention_days"])))
            except (TypeError, ValueError):
                pass
    return merged


def get_feature_flags() -> dict[str, Any]:
    """Read persisted voice & system feature flags from PostgreSQL with default fallback."""
    ensure_milestone4_tables()
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT value FROM public.system_settings WHERE key = 'voice_feature_flags' LIMIT 1"
                )
                row = cur.fetchone()
        if row and isinstance(row.get("value"), dict):
            sanitized = _sanitize_flags(row["value"])
            with _FLAGS_LOCK:
                _FALLBACK_FLAGS.update(sanitized)
            return sanitized
    except Exception as exc:
        logger.warning("Failed reading feature flags from DB: %s", exc)
    with _FLAGS_LOCK:
        return dict(_FALLBACK_FLAGS)


def update_feature_flags(updates: dict[str, Any]) -> dict[str, Any]:
    """Merge and persist Admin feature flag updates in PostgreSQL."""
    ensure_milestone4_tables()
    current = get_feature_flags()
    combined = {**current, **{k: v for k, v in (updates or {}).items() if v is not None}}
    sanitized = _sanitize_flags(combined)

    with _FLAGS_LOCK:
        _FALLBACK_FLAGS.update(sanitized)

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO public.system_settings (key, value, updated_at)
                    VALUES ('voice_feature_flags', %s::jsonb, now())
                    ON CONFLICT (key) DO UPDATE
                      SET value = EXCLUDED.value,
                          updated_at = now()
                    """,
                    (json.dumps(sanitized),),
                )
            conn.commit()
    except Exception as exc:
        logger.warning("Failed persisting feature flags to DB: %s", exc)
    return sanitized


def log_candidate_activity(
    candidate_name: str,
    candidate_email: str,
    event_type: str,
    action_label: str,
    description: str,
    candidate_id: str | None = None,
    cur=None,
) -> None:
    """Persist a candidate lifecycle/activity event (preserving snapshot name/email on delete)."""
    ensure_milestone4_tables()
    clean_name = (candidate_name or "").strip()[:120] or (candidate_email or "Candidate").split("@")[0][:120]
    clean_email = (candidate_email or "").strip().lower()[:254]
    clean_type = (event_type or "activity").strip()[:60]
    clean_label = (action_label or "Activity").strip()[:60]
    clean_desc = (description or "").strip()[:300]

    sql = """
        INSERT INTO public.candidate_activity_logs (
            candidate_id, candidate_name, candidate_email,
            event_type, action_label, description
        )
        VALUES (%s::uuid, %s, %s, %s, %s, %s)
    """
    params = (candidate_id or None, clean_name, clean_email, clean_type, clean_label, clean_desc)
    try:
        if cur is not None:
            cur.execute(sql, params)
            return
        with get_db_connection() as conn:
            with conn.cursor() as inner_cur:
                inner_cur.execute(sql, params)
            conn.commit()
    except Exception as exc:
        logger.warning("Candidate activity logging skipped: %s", exc)


def _seed_initial_candidate_activity(cur) -> None:
    """Seed initial activity snapshot once from existing accounts/resumes/screenings."""
    cur.execute("SELECT 1 FROM public.system_settings WHERE key = 'candidate_activity_seeded' LIMIT 1")
    if cur.fetchone():
        return
    cur.execute(
        """
        INSERT INTO public.system_settings (key, value, updated_at)
        VALUES ('candidate_activity_seeded', '{"seeded": true}'::jsonb, now())
        ON CONFLICT (key) DO NOTHING
        """
    )
    cur.execute("SELECT COUNT(*) AS cnt FROM public.candidate_activity_logs")
    if int((cur.fetchone() or {}).get("cnt") or 0) > 0:
        return

    cur.execute(
        """
        SELECT id::text AS id, full_name, email, created_at
        FROM public.users
        WHERE role = 'candidate'
        ORDER BY created_at DESC
        LIMIT 8
        """
    )
    for row in cur.fetchall():
        cur.execute(
            """
            INSERT INTO public.candidate_activity_logs (
                candidate_id, candidate_name, candidate_email,
                event_type, action_label, description, created_at
            )
            VALUES (%s::uuid, %s, %s, 'account_created', 'Created', 'Created candidate account', %s)
            """,
            (row["id"], row.get("full_name") or "", row.get("email") or "", row["created_at"]),
        )

    cur.execute(
        """
        SELECT r.candidate_id::text AS candidate_id, u.full_name, u.email, r.file_name,
               COALESCE(r.parsed_at, r.created_at) AS ts
        FROM public.resumes r
        JOIN public.users u ON u.id = r.candidate_id
        WHERE r.upload_status = 'parsed' AND u.role = 'candidate'
        ORDER BY ts DESC
        LIMIT 8
        """
    )
    for row in cur.fetchall():
        cur.execute(
            """
            INSERT INTO public.candidate_activity_logs (
                candidate_id, candidate_name, candidate_email,
                event_type, action_label, description, created_at
            )
            VALUES (%s::uuid, %s, %s, 'resume_uploaded', 'Resume Uploaded', %s, %s)
            """,
            (
                row["candidate_id"],
                row.get("full_name") or "",
                row.get("email") or "",
                f"Uploaded resume: {row.get('file_name') or 'resume'}",
                row["ts"],
            ),
        )


def fetch_recent_candidate_activity(limit: int = 8) -> list[dict[str, Any]]:
    """Return latest candidate lifecycle & profile activity events newest-first."""
    ensure_milestone4_tables()
    safe_limit = max(1, min(100, int(limit or 8)))
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _seed_initial_candidate_activity(cur)
            conn.commit()
            cur.execute(
                """
                SELECT id::text AS id,
                       candidate_id::text AS candidate_id,
                       candidate_name,
                       candidate_email,
                       event_type,
                       action_label,
                       description,
                       created_at
                FROM public.candidate_activity_logs
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                (safe_limit,),
            )
            return cur.fetchall()
