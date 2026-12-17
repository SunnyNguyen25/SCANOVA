-- SCANOVA schema v2: roles, users, batches and certificates.
-- Every upload (one or many files) creates one batch; every certificate belongs to a batch.

create type public.batch_status as enum ('pending', 'processing', 'completed', 'failed');
create type public.certificate_status as enum ('uploaded', 'processing', 'completed', 'needs_review', 'failed');

create table public.roles (
  role_id uuid primary key default gen_random_uuid(),
  role_name text not null unique check (role_name in ('admin', 'user'))
);

create table public.users (
  user_id uuid primary key references auth.users(id) on delete cascade,
  username text,
  full_name text,
  email text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.user_roles (
  user_id uuid not null references public.users(user_id) on delete cascade,
  role_id uuid not null references public.roles(role_id) on delete cascade,
  primary key (user_id, role_id)
);

create table public.batches (
  batch_id uuid primary key default gen_random_uuid(),
  batch_name text not null,
  status public.batch_status not null default 'pending',
  created_by uuid not null default auth.uid() references public.users(user_id),
  updated_by uuid not null default auth.uid() references public.users(user_id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.certificates (
  certificate_id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references public.users(user_id),
  batch_id uuid not null references public.batches(batch_id) on delete cascade,
  certificate_name text not null,
  certificate_type text,
  source_file_path text not null,
  status public.certificate_status not null default 'uploaded',
  result jsonb not null default '{}'::jsonb check (jsonb_typeof(result) = 'object'),
  created_by uuid not null default auth.uid() references public.users(user_id),
  updated_by uuid not null default auth.uid() references public.users(user_id),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index batches_created_by_created_at_idx
  on public.batches (created_by, created_at desc);
create index certificates_batch_id_idx
  on public.certificates (batch_id);
create index certificates_user_id_created_at_idx
  on public.certificates (user_id, created_at desc);
create index certificates_certificate_type_idx
  on public.certificates (certificate_type);
create index certificates_result_gin_idx
  on public.certificates using gin (result);

-- ---------------------------------------------------------------------------
-- Seed roles
-- ---------------------------------------------------------------------------
insert into public.roles (role_name) values ('admin'), ('user')
on conflict (role_name) do nothing;

-- ---------------------------------------------------------------------------
-- Timestamp / audit triggers
-- ---------------------------------------------------------------------------
create or replace function public.set_updated_at()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create or replace function public.set_updated_by()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if (select auth.uid()) is not null then
    new.updated_by = (select auth.uid());
  end if;
  return new;
end;
$$;

create trigger set_users_updated_at
  before update on public.users
  for each row execute function public.set_updated_at();

create trigger set_batches_updated_at
  before update on public.batches
  for each row execute function public.set_updated_at();

create trigger set_batches_updated_by
  before update on public.batches
  for each row execute function public.set_updated_by();

create trigger set_certificates_updated_at
  before update on public.certificates
  for each row execute function public.set_updated_at();

create trigger set_certificates_updated_by
  before update on public.certificates
  for each row execute function public.set_updated_by();

-- ---------------------------------------------------------------------------
-- Auth sync: create the profile and assign the "user" role on sign-up
-- ---------------------------------------------------------------------------
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  default_role_id uuid;
begin
  insert into public.users (user_id, username, full_name, email)
  values (
    new.id,
    coalesce(nullif(new.raw_user_meta_data ->> 'username', ''), split_part(coalesce(new.email, ''), '@', 1)),
    coalesce(nullif(new.raw_user_meta_data ->> 'full_name', ''), ''),
    coalesce(new.email, '')
  )
  on conflict (user_id) do nothing;

  select role_id into default_role_id from public.roles where role_name = 'user';
  if default_role_id is not null then
    insert into public.user_roles (user_id, role_id)
    values (new.id, default_role_id)
    on conflict do nothing;
  end if;

  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Backfill accounts that already existed in auth.users before this migration.
insert into public.users (user_id, username, full_name, email)
select
  u.id,
  coalesce(nullif(u.raw_user_meta_data ->> 'username', ''), split_part(coalesce(u.email, ''), '@', 1)),
  coalesce(nullif(u.raw_user_meta_data ->> 'full_name', ''), ''),
  coalesce(u.email, '')
from auth.users u
on conflict (user_id) do nothing;

insert into public.user_roles (user_id, role_id)
select u.user_id, r.role_id
from public.users u
cross join public.roles r
where r.role_name = 'user'
  and not exists (select 1 from public.user_roles ur where ur.user_id = u.user_id)
on conflict do nothing;

-- ---------------------------------------------------------------------------
-- RLS helpers
-- ---------------------------------------------------------------------------
create or replace function public.has_role(required_role text)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
    from public.user_roles ur
    join public.roles r on r.role_id = ur.role_id
    where ur.user_id = (select auth.uid())
      and r.role_name = required_role
  );
$$;

revoke all on function public.has_role(text) from public;
grant execute on function public.has_role(text) to authenticated;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------
alter table public.roles enable row level security;
alter table public.users enable row level security;
alter table public.user_roles enable row level security;
alter table public.batches enable row level security;
alter table public.certificates enable row level security;

-- roles (fixed list: "admin" and "user" are seeded above and never changed by clients)
create policy "Authenticated users can read roles"
  on public.roles for select to authenticated
  using (true);

-- users
create policy "Users can read their own profile"
  on public.users for select to authenticated
  using ((select auth.uid()) = user_id or public.has_role('admin'));

create policy "Users can update their own profile"
  on public.users for update to authenticated
  using ((select auth.uid()) = user_id or public.has_role('admin'))
  with check ((select auth.uid()) = user_id or public.has_role('admin'));

-- user_roles
create policy "Users can read their own roles"
  on public.user_roles for select to authenticated
  using ((select auth.uid()) = user_id or public.has_role('admin'));

create policy "Admins can assign roles"
  on public.user_roles for insert to authenticated
  with check (public.has_role('admin'));

create policy "Admins can revoke roles"
  on public.user_roles for delete to authenticated
  using (public.has_role('admin'));

-- batches
create policy "Users can read their own batches"
  on public.batches for select to authenticated
  using ((select auth.uid()) = created_by or public.has_role('admin'));

create policy "Users can create their own batches"
  on public.batches for insert to authenticated
  with check (
    (select auth.uid()) = created_by
    and (select auth.uid()) = updated_by
  );

create policy "Users can update their own batches"
  on public.batches for update to authenticated
  using ((select auth.uid()) = created_by or public.has_role('admin'))
  with check ((select auth.uid()) = created_by or public.has_role('admin'));

create policy "Users can delete their own batches"
  on public.batches for delete to authenticated
  using ((select auth.uid()) = created_by or public.has_role('admin'));

-- certificates
create policy "Users can read their own certificates"
  on public.certificates for select to authenticated
  using ((select auth.uid()) = user_id or public.has_role('admin'));

create policy "Users can create certificates in their own batches"
  on public.certificates for insert to authenticated
  with check (
    (select auth.uid()) = user_id
    and (select auth.uid()) = created_by
    and (select auth.uid()) = updated_by
    and exists (
      select 1 from public.batches b
      where b.batch_id = certificates.batch_id
        and b.created_by = (select auth.uid())
    )
  );

create policy "Users can update their own certificates"
  on public.certificates for update to authenticated
  using ((select auth.uid()) = user_id or public.has_role('admin'))
  with check ((select auth.uid()) = user_id or public.has_role('admin'));

create policy "Users can delete their own certificates"
  on public.certificates for delete to authenticated
  using ((select auth.uid()) = user_id or public.has_role('admin'));

-- ---------------------------------------------------------------------------
-- Promote an account to admin (run in the Supabase SQL editor after that
-- account has signed up; every new account only gets the "user" role):
--
--   insert into public.user_roles (user_id, role_id)
--   select u.user_id, r.role_id
--   from public.users u
--   cross join public.roles r
--   where u.email = 'admin@example.com'
--     and r.role_name = 'admin'
--   on conflict do nothing;
-- ---------------------------------------------------------------------------
