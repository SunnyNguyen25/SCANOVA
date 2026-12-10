import ieltsExtractionSchema from "../schemas/ielts-fields.json"
import type { ValidationReport } from "../lib/ocr"

type ExtractionField = { key: string; label: string }

type IeltsReviewGridProps = {
  data: Record<string, unknown>
  onChange: (key: string, value: string) => void
  validation?: ValidationReport
}

const fields = ieltsExtractionSchema.fields as ExtractionField[]
const NEEDS_CHECK = new Set(["invalid", "inconsistent", "missing", "unrecognized"])

export function IeltsReviewGrid({ data, onChange, validation }: IeltsReviewGridProps) {
  return (
    <>
      {validation?.needs_review && (
        <p className="validation-summary">
          Some fields need checking against the certificate. They are marked in orange.
        </p>
      )}
      {fields.map(({ key, label }) => {
        const value = data[key]
        const issue = validation?.issues[key]
        const tone = issue ? (NEEDS_CHECK.has(issue.status) ? "check" : "fixed") : ""
        return (
          <label key={key} className={tone ? `field-${tone}` : undefined}>
            {label}
            <input
              value={
                value == null
                  ? ""
                  : typeof value === "string"
                    ? value
                    : JSON.stringify(value)
              }
              placeholder="Not detected"
              onChange={(event) => onChange(key, event.target.value)}
            />
            {issue && (
              <span className="field-note">
                {issue.message}
                {issue.suggestions?.map((suggestion) => (
                  <button
                    key={suggestion}
                    type="button"
                    className="suggestion"
                    onClick={(event) => {
                      event.preventDefault()
                      onChange(key, suggestion)
                    }}
                  >
                    {suggestion}
                  </button>
                ))}
              </span>
            )}
          </label>
        )
      })}
    </>
  )
}
