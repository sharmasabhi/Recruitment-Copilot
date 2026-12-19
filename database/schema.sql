-- Recruitment Copilot - Milestone 1 schema
-- Run in Supabase SQL Editor. Uses public.users for authentication and user IDs.
create extension if not exists pgcrypto;

create table if not exists public.users (
  id uuid primary key default gen_random_uuid(),
  full_name text not null default '',
  email text not null unique,
  password_hash text not null,
  role text not null default 'candidate' check (role in ('candidate','hr_manager','admin')),
  is_active boolean not null default true,
  last_active_at timestamptz,
  created_at timestamptz not null default now()
);

create unique index if not exists idx_users_email_lower on public.users(lower(email));
create index if not exists idx_users_role on public.users(role);

create table if not exists public.profiles (
  id uuid primary key references public.users(id) on delete cascade,
  full_name text not null default '',
  email text not null,
  phone text,
  role text not null default 'candidate' check (role in ('candidate','hr_manager','admin')),
  linkedin_url text,
  github_url text,
  portfolio_url text,
  summary text,
  location text,
  profile_completion integer not null default 0 check (profile_completion between 0 and 100),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.skills (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid not null references public.profiles(id) on delete cascade,
  skill_name text not null,
  skill_type text not null default 'other',
  unique(candidate_id, skill_name)
);

create table if not exists public.education (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid not null references public.profiles(id) on delete cascade,
  degree text,
  institution text,
  field_of_study text,
  graduation_year integer,
  grade text
);

create table if not exists public.experience (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid not null references public.profiles(id) on delete cascade,
  job_title text,
  company text,
  start_date text,
  end_date text,
  description text
);

create table if not exists public.projects (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid not null references public.profiles(id) on delete cascade,
  project_name text,
  description text,
  technologies text,
  project_url text
);

create table if not exists public.certifications (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid not null references public.profiles(id) on delete cascade,
  certification_name text,
  issuing_organization text,
  issue_date text,
  credential_url text
);

create table if not exists public.resumes (
  id uuid primary key default gen_random_uuid(),
  candidate_id uuid not null references public.profiles(id) on delete cascade,
  file_name text not null,
  file_path text,
  file_type text not null,
  upload_status text not null default 'uploaded' check (upload_status in ('uploaded','processing','parsed','failed')),
  extracted_text text,
  parsed_data jsonb,
  error_message text,
  parse_duration_ms integer,
  created_at timestamptz not null default now(),
  parsed_at timestamptz
);

create index if not exists idx_profiles_role on public.profiles(role);
create index if not exists idx_skills_candidate on public.skills(candidate_id);
create index if not exists idx_education_candidate on public.education(candidate_id);
create index if not exists idx_experience_candidate on public.experience(candidate_id);
create index if not exists idx_resumes_candidate on public.resumes(candidate_id);

-- RLS enabled. public.users is strictly backend-only (no anon/authenticated policies).
alter table public.users enable row level security;
alter table public.profiles enable row level security;
alter table public.skills enable row level security;
alter table public.education enable row level security;
alter table public.experience enable row level security;
alter table public.projects enable row level security;
alter table public.certifications enable row level security;
alter table public.resumes enable row level security;

-- Keep public.profiles synced when rows are created in public.users.
create or replace function public.sync_profile_from_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, full_name, email, role)
  values (new.id, new.full_name, new.email, new.role)
  on conflict (id) do update
    set full_name = excluded.full_name,
        email = excluded.email,
        role = excluded.role,
        updated_at = now();
  return new;
end;
$$;

drop trigger if exists trg_sync_profile_from_user on public.users;
create trigger trg_sync_profile_from_user
  after insert on public.users
  for each row execute function public.sync_profile_from_user();

-- Role protection against client-session privilege escalation.
create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.profiles
    where id = auth.uid()
      and role in ('admin', 'hr_manager')
  );
$$;

create or replace function public.enforce_profile_role_security()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if current_user in ('anon', 'authenticated') then
    if tg_op = 'INSERT' then
      new.role := 'candidate';
    elsif tg_op = 'UPDATE' and new.role is distinct from old.role then
      raise exception 'Role changes are not permitted from client sessions.';
    end if;
  end if;
  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists trg_profiles_role_security on public.profiles;
create trigger trg_profiles_role_security
  before insert or update on public.profiles
  for each row execute function public.enforce_profile_role_security();

drop policy if exists "profiles read own" on public.profiles;
drop policy if exists "profiles read own or admin" on public.profiles;
create policy "profiles read own or admin" on public.profiles for select to authenticated using (id = auth.uid() or public.is_admin());

drop policy if exists "profiles update own" on public.profiles;
create policy "profiles update own" on public.profiles for update to authenticated using (id = auth.uid()) with check (id = auth.uid() and (role = 'candidate' or public.is_admin()));

drop policy if exists "profiles insert own" on public.profiles;
create policy "profiles insert own" on public.profiles for insert to authenticated with check (id = auth.uid() and role = 'candidate');

drop policy if exists "skills own" on public.skills;
create policy "skills own" on public.skills for all to authenticated using (candidate_id = auth.uid() or public.is_admin()) with check (candidate_id = auth.uid());

drop policy if exists "education own" on public.education;
create policy "education own" on public.education for all to authenticated using (candidate_id = auth.uid() or public.is_admin()) with check (candidate_id = auth.uid());

drop policy if exists "experience own" on public.experience;
create policy "experience own" on public.experience for all to authenticated using (candidate_id = auth.uid() or public.is_admin()) with check (candidate_id = auth.uid());

drop policy if exists "projects own" on public.projects;
create policy "projects own" on public.projects for all to authenticated using (candidate_id = auth.uid() or public.is_admin()) with check (candidate_id = auth.uid());

drop policy if exists "certifications own" on public.certifications;
create policy "certifications own" on public.certifications for all to authenticated using (candidate_id = auth.uid() or public.is_admin()) with check (candidate_id = auth.uid());

drop policy if exists "resumes own" on public.resumes;
create policy "resumes own" on public.resumes for all to authenticated using (candidate_id = auth.uid() or public.is_admin()) with check (candidate_id = auth.uid());


-- =====================================================================
-- Recruitment Copilot - Milestone 3 schema (AI Interview & ATS Sync)
-- =====================================================================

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
  created_by text,
  created_at timestamptz not null default now(),
  completed_at timestamptz
);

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


-- =====================================================================
-- Recruitment Copilot - Milestone 4 schema (Voice Screening & Feedback)
-- =====================================================================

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

create table if not exists public.system_settings (
  key text primary key,
  value jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now()
);
