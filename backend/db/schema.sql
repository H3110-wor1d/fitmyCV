-- fitmyCV Core schema. Run this once against a fresh Supabase (or any Postgres)
-- database before starting the backend. No auth.users dependency -- user_id is
-- just a plain UUID column, since this build has no login (see backend/deps.py).

create table if not exists public.sessions (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    title text not null default 'New chat',
    created_at timestamptz not null default now(),
    last_active timestamptz not null default now()
);

create table if not exists public.chat_messages (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    session_id uuid not null references public.sessions(id) on delete cascade,
    role text not null,
    message_type text not null default 'text',
    content text not null default '',
    payload jsonb not null default '{}'::jsonb,
    intent text,
    created_at timestamptz not null default now()
);

create table if not exists public.resumes (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    session_id uuid references public.sessions(id) on delete set null,
    original_filename text not null,
    storage_bucket text not null default 'resumes',
    storage_path text not null,
    raw_text text not null default '',
    structured_json jsonb not null default '{}'::jsonb,
    uploaded_at timestamptz not null default now()
);

create table if not exists public.user_resumes (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    storage_path text not null,
    original_filename text not null,
    parsed_data jsonb,
    profile_summary jsonb,
    uploaded_at timestamptz default now(),
    updated_at timestamptz default now()
);

create table if not exists public.applications (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    session_id uuid references public.sessions(id) on delete set null,
    company text not null,
    role text not null,
    email text,
    date_applied date not null default current_date,
    status text not null default 'Applied',
    notes text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists public.generated_files (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    session_id uuid references public.sessions(id) on delete set null,
    file_type text not null,
    storage_bucket text not null default 'generated',
    storage_path text not null,
    filename text not null,
    company text,
    created_at timestamptz not null default now()
);

create table if not exists public.user_preferences (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    preferences jsonb not null default '[]'::jsonb,
    updated_at timestamptz default now()
);

create index if not exists idx_sessions_user_id on public.sessions (user_id);
create index if not exists idx_chat_messages_session_id on public.chat_messages (session_id);
create index if not exists idx_resumes_user_id on public.resumes (user_id);
create index if not exists idx_applications_user_id on public.applications (user_id);
create index if not exists idx_generated_files_user_id on public.generated_files (user_id);

-- Storage: create two buckets in the Supabase dashboard (Storage tab), both
-- private (not public) -- "resumes" and "generated". The backend signs
-- short-lived download URLs itself (see storage.py), so the buckets never
-- need to be publicly readable.
