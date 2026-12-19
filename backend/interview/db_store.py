"""PostgreSQL schema auto-initialization & persistence helpers for Milestone 3."""

from __future__ import annotations

import logging
import threading

from app.db import get_db_connection

logger = logging.getLogger(__name__)

_INIT_LOCK = threading.Lock()
_TABLES_ENSURED = False

_DDL = """
create table if not exists public.interview_sessions (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid references public.users(id) on delete set null,
  candidate_name text not null default '',
  candidate_email text not null default '',
  job_role text not null,
  difficulty text not null default 'Medium',
  status text not null default 'in_progress' check (status in ('in_progress','completed')),
  questions jsonb not null default '[]'::jsonb,
  answers jsonb not null default '[]'::jsonb,
  ats_provider text,
  created_by text,
  created_at timestamptz not null default now(),
  completed_at timestamptz
);

alter table public.interview_sessions add column if not exists ats_provider text;

create index if not exists idx_interview_sessions_candidate on public.interview_sessions(candidate_id);
create index if not exists idx_interview_sessions_status on public.interview_sessions(status);

create table if not exists public.interview_reports (
  id uuid primary key default gen_random_uuid(),
  session_id uuid unique references public.interview_sessions(id) on delete cascade,
  candidate_id uuid references public.users(id) on delete set null,
  candidate_name text not null,
  candidate_email text not null default '',
  job_role text not null,
  difficulty text not null default 'Medium',
  overall_score numeric(5,2) not null,
  technical_score numeric(5,2) not null default 0,
  clarity_score numeric(5,2) not null default 0,
  completeness_score numeric(5,2) not null default 0,
  recommendation text not null,
  matched_concepts jsonb not null default '[]'::jsonb,
  missing_concepts jsonb not null default '[]'::jsonb,
  question_breakdown jsonb not null default '[]'::jsonb,
  ats_provider text,
  ats_status text,
  created_at timestamptz not null default now()
);

create index if not exists idx_interview_reports_candidate on public.interview_reports(candidate_id);
create index if not exists idx_interview_reports_created on public.interview_reports(created_at desc);

create table if not exists public.ats_sync_logs (
  id uuid primary key default gen_random_uuid(),
  provider text not null,
  action text not null,
  candidate_name text not null default '',
  candidate_email text not null default '',
  status_pushed text not null default '',
  result text not null default 'success',
  mode text not null default 'sandbox',
  details jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_ats_sync_logs_provider on public.ats_sync_logs(provider);
create index if not exists idx_ats_sync_logs_created on public.ats_sync_logs(created_at desc);
"""


def ensure_milestone3_tables(force: bool = False) -> bool:
    """Create Milestone 3 PostgreSQL tables if missing; safe to call repeatedly."""
    global _TABLES_ENSURED
    if _TABLES_ENSURED and not force:
        return True

    with _INIT_LOCK:
        if _TABLES_ENSURED and not force:
            return True
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_DDL)
                conn.commit()
            _TABLES_ENSURED = True
            return True
        except Exception as exc:
            logger.warning("Milestone 3 table initialization deferred: %s", exc)
            return False
