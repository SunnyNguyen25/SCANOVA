// In production the FastAPI server serves both the web app and OCR endpoints.
// A configured URL remains available for external deployments.
const ocrApiUrl = import.meta.env.VITE_OCR_API_URL || ""
// IELTS extractor: "layoutlm" (default) or "hybrid" (FUNSD form fields plus
// the bundled IELTS score model).
const ieltsExtractorSetting = (import.meta.env.VITE_IELTS_EXTRACTOR || "layoutlm").toLowerCase()
const ieltsExtractor = ieltsExtractorSetting === "hybrid" ? "hybrid" : "layoutlm"

export type ValidationStatus =
  | "corrected"
  | "computed"
  | "invalid"
  | "inconsistent"
  | "missing"
  | "unrecognized"

export type FieldIssue = {
  status: ValidationStatus
  message: string
  original?: string | null
  suggestions?: string[]
}

export type ValidationReport = {
  needs_review: boolean
  issues: Record<string, FieldIssue>
}

export type Extraction = {
  fields: Record<string, unknown>
  validation?: ValidationReport
  engine?: string
}

async function post(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${ocrApiUrl}${path}`, { method: "POST", ...init })
  } catch {
    throw new Error("Application service is offline. Run: pnpm start")
  }
}

async function extractWithLayoutlm(file: File, hybrid = false): Promise<Extraction> {
  const formData = new FormData()
  formData.append("file", file)
  const response = await post(hybrid ? "/extract/hybrid" : "/extract/layoutlm", { body: formData })
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 503) {
      throw new Error(
        body?.detail ||
          "LayoutLMv3 extraction is not available on the server. Install requirements-layoutlm.txt and restart the server.",
      )
    }
    throw new Error(body?.detail || "LayoutLMv3 could not read this certificate.")
  }
  return { fields: body.result, validation: body.validation, engine: hybrid ? "FUNSD + IELTS" : "LayoutLMv3" }
}

export async function extractCertificate(
  file: File,
  extractIelts = true,
): Promise<Extraction> {
  if (extractIelts) {
    return extractWithLayoutlm(file, ieltsExtractor === "hybrid")
  }

  const formData = new FormData()
  formData.append("file", file)
  const response = await post("/ocr", { body: formData })
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.detail || "OCR service could not process this file.")
  return { fields: body.result }
}
