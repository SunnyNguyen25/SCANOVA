import { supabase } from "./supabase"
import { certificateBucket } from "./certificates"

export type BatchStatus = "pending" | "processing" | "completed" | "failed"

export type Batch = {
  batch_id: string
  batch_name: string
  status: BatchStatus
  created_by: string
  updated_by: string
  created_at: string
  updated_at: string
}

export async function listBatches(): Promise<Batch[]> {
  const { data, error } = await supabase
    .from("batches")
    .select("*")
    .order("created_at", { ascending: false })
  if (error) throw error
  return (data ?? []) as Batch[]
}

export async function createBatch(batchName: string, userId: string): Promise<Batch> {
  const { data, error } = await supabase
    .from("batches")
    .insert({
      batch_name: batchName.trim(),
      status: "pending",
      created_by: userId,
      updated_by: userId,
    })
    .select()
    .single()
  if (error) throw error
  return data as Batch
}

export async function updateBatchStatus(batchId: string, status: BatchStatus) {
  const { error } = await supabase.from("batches").update({ status }).eq("batch_id", batchId)
  if (error) throw error
}

export async function deleteBatch(batch: Batch) {
  const { data: certificates, error: readError } = await supabase
    .from("certificates")
    .select("source_file_path")
    .eq("batch_id", batch.batch_id)
  if (readError) throw readError

  const paths = ((certificates ?? []) as Array<{ source_file_path: string | null }>)
    .map((certificate) => certificate.source_file_path)
    .filter((path): path is string => Boolean(path))
  if (paths.length) {
    const { error: storageError } = await supabase.storage.from(certificateBucket).remove(paths)
    if (storageError) throw storageError
  }

  // Certificates cascade with the batch row.
  const { error } = await supabase.from("batches").delete().eq("batch_id", batch.batch_id)
  if (error) throw error
}
