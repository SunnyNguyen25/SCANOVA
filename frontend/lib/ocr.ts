// In production the FastAPI server serves both the web app and OCR endpoints.
// A configured URL remains available for external deployments.
const ocrApiUrl = import.meta.env.VITE_OCR_API_URL || ""
// IELTS extractor: "layoutlm" (default), "hybrid" (FUNSD form fields plus IELTS
// score model), or "gemini". When LayoutLMv3
// is not installed on the server, uploads fall back to Gemini automatically.
const ieltsExtractor = (import.meta.env.VITE_IELTS_EXTRACTOR || "layoutlm").toLowerCase()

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

// Returns null when LayoutLMv3 is not installed on the server (HTTP 503).
async function extractWithLayoutlm(file: File, hybrid = false): Promise<Extraction | null> {
  const formData = new FormData()
  formData.append("file", file)
  const response = await post(hybrid ? "/extract/hybrid" : "/extract/layoutlm", { body: formData })
  const body = await response.json().catch(() => null)
  if (response.status === 503) return null
  if (!response.ok) throw new Error(body?.detail || "LayoutLMv3 could not read this certificate.")
  return { fields: body.result, validation: body.validation, engine: hybrid ? "FUNSD + IELTS" : "LayoutLMv3" }
}

export async function extractCertificate(
  file: File,
  extractIelts = true,
): Promise<Extraction> {
  if (extractIelts && (ieltsExtractor === "layoutlm" || ieltsExtractor === "hybrid")) {
    const extraction = await extractWithLayoutlm(file, ieltsExtractor === "hybrid")
    if (extraction) return extraction
  }

  const formData = new FormData()
  formData.append("file", file)
  const response = await post("/ocr", { body: formData })
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.detail || "OCR service could not process this file.")
  if (!extractIelts) return { fields: body.result }

  const rawText = body?.result?.raw_text
  if (typeof rawText !== "string" || !rawText.trim()) {
    throw new Error("OCR returned no text to extract.")
  }
  const extractionResponse = await post("/extract/ielts", {
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ocr_text: rawText }),
  })
  const extraction = await extractionResponse.json().catch(() => null)
  if (!extractionResponse.ok) {
    throw new Error(extraction?.detail || "AI could not extract IELTS fields.")
  }
  return { fields: extraction.result, validation: extraction.validation, engine: "Gemini" }
}
