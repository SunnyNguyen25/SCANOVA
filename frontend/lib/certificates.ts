import { supabase } from "./supabase"

export type CertificateStatus = "uploaded" | "processing" | "completed" | "needs_review" | "failed"

export type Certificate = {
  certificate_id: string
  user_id: string
  batch_id: string
  certificate_name: string
  certificate_type: string | null
  source_file_path: string
  status: CertificateStatus
  result: Record<string, unknown>
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export type CertificateWithBatch = Certificate & {
  batch_name: string | null
}

export const certificateBucket = "certificate-files"

export function safeFileName(name: string) {
  return name.replace(/[^a-zA-Z0-9._-]/g, "-")
}

/** Storage object path: {user_id}/{batch_id}/{certificate_id}-{file_name} */
export function certificateStoragePath(
  userId: string,
  batchId: string,
  certificateId: string,
  fileName: string,
) {
  return `${userId}/${batchId}/${certificateId}-${safeFileName(fileName)}`
}

export async function createCertificateRecord(input: {
  certificate_id: string
  user_id: string
  batch_id: string
  certificate_name: string
  source_file_path: string
}): Promise<Certificate> {
  const { data, error } = await supabase
    .from("certificates")
    .insert({
      ...input,
      status: "uploaded",
      result: {},
      created_by: input.user_id,
      updated_by: input.user_id,
    })
    .select()
    .single()
  if (error) throw error
  return data as Certificate
}

export async function uploadCertificateFile(path: string, file: File) {
  const { error } = await supabase.storage.from(certificateBucket).upload(path, file, {
    contentType: file.type || undefined,
    upsert: false,
  })
  if (error) throw error
}

export async function updateCertificate(
  certificateId: string,
  patch: Partial<
    Pick<Certificate, "certificate_name" | "certificate_type" | "status" | "result">
  >,
): Promise<Certificate> {
  const { data, error } = await supabase
    .from("certificates")
    .update(patch)
    .eq("certificate_id", certificateId)
    .select()
    .single()
  if (error) throw error
  return data as Certificate
}

export async function deleteCertificate(certificate: Certificate) {
  if (certificate.source_file_path) {
    const { error: storageError } = await supabase.storage
      .from(certificateBucket)
      .remove([certificate.source_file_path])
    if (storageError) throw storageError
  }
  const { error } = await supabase
    .from("certificates")
    .delete()
    .eq("certificate_id", certificate.certificate_id)
  if (error) throw error
}

export async function getCertificatePreviewUrl(path: string) {
  if (!path) return ""
  const { data, error } = await supabase.storage
    .from(certificateBucket)
    .createSignedUrl(path, 60 * 60)
  if (error) throw error
  return data.signedUrl
}

export async function listCertificatesByBatch(batchId: string): Promise<Certificate[]> {
  const { data, error } = await supabase
    .from("certificates")
    .select("*")
    .eq("batch_id", batchId)
    .order("created_at", { ascending: true })
  if (error) throw error
  return (data ?? []) as Certificate[]
}

export async function listCertificates(): Promise<CertificateWithBatch[]> {
  const { data, error } = await supabase
    .from("certificates")
    .select("*, batches(batch_name)")
    .order("created_at", { ascending: false })
  if (error) throw error
  return ((data ?? []) as Array<Certificate & { batches: { batch_name: string } | null }>).map(
    (row) => {
      const { batches, ...certificate } = row
      return { ...certificate, batch_name: batches?.batch_name ?? null }
    },
  )
}
