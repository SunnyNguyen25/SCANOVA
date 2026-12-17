-- Private storage bucket for original certificate files.
-- Files are stored under: {user_id}/{batch_id}/{certificate_id}-{file_name}

insert into storage.buckets (id, name, public)
values ('certificate-files', 'certificate-files', false)
on conflict (id) do nothing;

create policy "Users can upload their certificate files"
  on storage.objects for insert to authenticated
  with check (
    bucket_id = 'certificate-files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

create policy "Users can view their certificate files"
  on storage.objects for select to authenticated
  using (
    bucket_id = 'certificate-files'
    and (
      (storage.foldername(name))[1] = (select auth.uid())::text
      or public.has_role('admin')
    )
  );

create policy "Users can update their certificate files"
  on storage.objects for update to authenticated
  using (
    bucket_id = 'certificate-files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  )
  with check (
    bucket_id = 'certificate-files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

create policy "Users can delete their certificate files"
  on storage.objects for delete to authenticated
  using (
    bucket_id = 'certificate-files'
    and (
      (storage.foldername(name))[1] = (select auth.uid())::text
      or public.has_role('admin')
    )
  );
