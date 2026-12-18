import {
  ChangeEvent,
  DragEvent,
  FormEvent,
  ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import type { Session } from "@supabase/supabase-js"
import {
  certificateStoragePath,
  createCertificateRecord,
  deleteCertificate,
  getCertificatePreviewUrl,
  listCertificates,
  listCertificatesByBatch,
  updateCertificate,
  uploadCertificateFile,
  type Certificate,
  type CertificateStatus,
  type CertificateWithBatch,
} from "./lib/certificates"
import {
  createBatch,
  deleteBatch,
  listBatches,
  updateBatchStatus,
  type Batch,
  type BatchStatus,
} from "./lib/batches"
import {
  getCurrentUserRoles,
  listUsersWithRoles,
  setUserRole,
  type RoleName,
  type UserWithRoles,
} from "./lib/roles"
import { extractCertificate } from "./lib/ocr"
import { supabase } from "./lib/supabase"
import { IeltsReviewGrid } from "./components/IeltsReviewGrid"
import { ResizableSplit } from "./components/ResizableSplit"

type Page = "home" | "batches" | "upload" | "admin"

const pages: Page[] = ["home", "batches", "upload", "admin"]

type AnyStatus = BatchStatus | CertificateStatus

const statusLabels: Record<AnyStatus, string> = {
  pending: "Pending",
  uploaded: "Uploaded",
  processing: "Processing",
  completed: "Completed",
  needs_review: "Needs review",
  failed: "Failed",
}

const certificateStatuses: CertificateStatus[] = [
  "uploaded",
  "processing",
  "completed",
  "needs_review",
  "failed",
]

const batchStatuses: BatchStatus[] = ["pending", "processing", "completed", "failed"]

function errorMessage(reason: unknown, fallback: string) {
  if (reason instanceof Error && reason.message) return reason.message
  if (reason && typeof reason === "object" && "message" in reason) {
    const message = (reason as { message?: unknown }).message
    if (typeof message === "string" && message) return message
  }
  return fallback
}

function formatDate(value: string) {
  return new Date(value).toLocaleString()
}

function readableKey(key: string) {
  return key
    .replace(/([A-Z])/g, " $1")
    .replace(/[_-]/g, " ")
    .replace(/^./, (letter) => letter.toUpperCase())
}

function monthKey(date: Date) {
  return `${date.getFullYear()}-${date.getMonth()}`
}

function lastMonths(count: number) {
  const now = new Date()
  return Array.from({ length: count }, (_, index) => {
    const date = new Date(now.getFullYear(), now.getMonth() - (count - 1 - index), 1)
    return {
      key: monthKey(date),
      label: date.toLocaleString("en", { month: "short" }),
    }
  })
}

function readCertificateType(result: Record<string, unknown>): string | null {
  const value = result.certificate_type ?? result.certificateType
  return typeof value === "string" && value.trim() ? value.trim() : null
}

function Icon({ name, size = 18 }: { name: string; size?: number }) {
  const paths: Record<string, ReactNode> = {
    search: (
      <>
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-4-4" />
      </>
    ),
    sun: (
      <>
        <circle cx="12" cy="12" r="3.5" />
        <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
      </>
    ),
    globe: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M3 12h18M12 3c3 3.2 3 14.8 0 18M12 3c-3 3.2-3 14.8 0 18" />
      </>
    ),
    file: (
      <>
        <rect x="5" y="3" width="14" height="18" rx="2" />
        <path d="M9 8h6M9 12h6M9 16h4" />
      </>
    ),
    folder: (
      <path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6Z" />
    ),
    check: <path d="m5 12 4 4L19 6" />,
    clock: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v5l3 2" />
      </>
    ),
    list: (
      <>
        <path d="M9 6h11M9 12h11M9 18h11" />
        <path d="m4 6 .5.5L6 5M4 12l.5.5L6 11M4 18l.5.5L6 17" />
      </>
    ),
    chevron: <path d="m8 10 4 4 4-4" />,
    upload: (
      <>
        <path d="M12 16V4m0 0L7 9m5-5 5 5" />
        <path d="M5 15v4h14v-4" />
      </>
    ),
    spark: (
      <>
        <path d="m12 3 1.2 4.3L17 9l-3.8 1.7L12 15l-1.2-4.3L7 9l3.8-1.7L12 3Z" />
        <path d="m18.5 15 .6 2.2L21 18l-1.9.8-.6 2.2-.6-2.2L16 18l1.9-.8.6-2.2Z" />
      </>
    ),
    refresh: (
      <>
        <path d="M20 6v5h-5" />
        <path d="M4 18v-5h5" />
        <path d="M18.5 9A7 7 0 0 0 6 6.5L4 11M5.5 15A7 7 0 0 0 18 17.5l2-4.5" />
      </>
    ),
    plus: <path d="M12 5v14M5 12h14" />,
    close: <path d="m6 6 12 12M18 6 6 18" />,
    trash: <path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6" />,
    logout: (
      <>
        <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
        <path d="m16 17 5-5-5-5M21 12H9" />
      </>
    ),
    shield: (
      <path d="M12 3 4 6v6c0 5 3.5 7.5 8 9 4.5-1.5 8-4 8-9V6l-8-3Z" />
    ),
    files: (
      <>
        <path d="M8 3h8l4 4v10a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z" />
        <path d="M16 3v4h4" />
      </>
    ),
    panelHide: (
      <>
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <path d="M9 4v16" />
        <path d="m15 9-3 3 3 3" />
      </>
    ),
    panelShow: (
      <>
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <path d="M9 4v16" />
        <path d="m13 9 3 3-3 3" />
      </>
    ),
    external: (
      <>
        <path d="M14 4h6v6" />
        <path d="M20 4l-9 9" />
        <path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4" />
      </>
    ),
    minus: <path d="M5 12h14" />,
  }
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  )
}

function StatusPill({ status }: { status: AnyStatus }) {
  return (
    <span className={`status ${status}`}>
      <i />
      {statusLabels[status]}
    </span>
  )
}

function AppShell({
  page,
  onNavigate,
  isAdmin,
  email,
  displayName,
  onSignOut,
  children,
}: {
  page: Page
  onNavigate: (page: Page) => void
  isAdmin: boolean
  email: string
  displayName: string
  onSignOut: () => void
  children: ReactNode
}) {
  const [mobileOpen, setMobileOpen] = useState(false)
  const navItems: { key: Page; label: string; icon?: string }[] = [
    { key: "home", label: "Home" },
    { key: "batches", label: "Batches" },
    { key: "upload", label: "Batch Upload" },
  ]
  if (isAdmin) navItems.push({ key: "admin", label: "Admin", icon: "shield" })
  const initial = (displayName || email || "?").trim().charAt(0).toUpperCase() || "?"

  return (
    <div className="app-shell">
      <header className="topbar">
        <button
          className="brand"
          onClick={() => onNavigate("home")}
          aria-label="Go to home"
        >
          <span className="brand-mark">
            <span>ϟ</span>
          </span>
          <span>SCANOVA</span>
        </button>
        <button
          className="mobile-menu"
          onClick={() => setMobileOpen(!mobileOpen)}
          aria-label="Toggle navigation"
        >
          <span />
          <span />
          <span />
        </button>
        <nav
          className={mobileOpen ? "main-nav open" : "main-nav"}
          aria-label="Main navigation"
        >
          {navItems.map((item) => (
            <button
              key={item.key}
              className={page === item.key ? "active" : ""}
              onClick={() => {
                onNavigate(item.key)
                setMobileOpen(false)
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>
        <div className="top-actions">
          <button className="icon-button" aria-label="Toggle theme">
            <Icon name="sun" />
          </button>
          <button className="icon-button" aria-label="Language">
            <Icon name="globe" />
          </button>
          <button className="avatar" aria-label={`Signed in as ${email}`} title={email}>
            {initial}
          </button>
          <button
            className="icon-button"
            aria-label="Sign out"
            title="Sign out"
            onClick={onSignOut}
          >
            <Icon name="logout" />
          </button>
        </div>
      </header>
      <main>{children}</main>
    </div>
  )
}

function SearchField({
  value,
  onChange,
  placeholder = "Search...",
}: {
  value: string
  onChange: (value: string) => void
  placeholder?: string
}) {
  return (
    <label className="search-field">
      <Icon name="search" size={17} />
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
      />
      {value && (
        <button onClick={() => onChange("")} aria-label="Clear search">
          <Icon name="close" size={14} />
        </button>
      )}
    </label>
  )
}

function Hero() {
  return (
    <section className="hero-card">
      <div className="hero-copy">
        <span>Welcome to</span>
        <h1>SCANOVA</h1>
        <p>
          Scan English certificates quickly and
          <br />
          accurately with OCR.
        </p>
      </div>
      <div className="sun-disc" />
      <div className="mountains" aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
        <i />
      </div>
    </section>
  )
}

function Stats({ items }: { items: { label: string; value: string; icon: string }[] }) {
  return (
    <div className="stats-grid">
      {items.map((stat) => (
        <article className="stat-card" key={stat.label}>
          <div>
            <span>{stat.label}</span>
            <strong>{stat.value}</strong>
          </div>
          <span className="stat-icon">
            <Icon name={stat.icon} size={22} />
          </span>
        </article>
      ))}
    </div>
  )
}

function LineChart({ certificates }: { certificates: Certificate[] }) {
  const months = useMemo(() => {
    const series = lastMonths(12).map((month) => ({ ...month, count: 0 }))
    for (const certificate of certificates) {
      const entry = series.find((month) => month.key === monthKey(new Date(certificate.created_at)))
      if (entry) entry.count += 1
    }
    return series
  }, [certificates])

  const max = Math.max(1, ...months.map((month) => month.count))
  const step = 462 / Math.max(1, months.length - 1)
  const coords = months.map((month, index) => ({
    x: Math.round(index * step * 10) / 10,
    y: Math.round((125 - (month.count / max) * 100) * 10) / 10,
  }))
  const points = coords.map((point) => `${point.x},${point.y}`).join(" ")
  const yTicks = [max, Math.round(max * 0.75), Math.round(max * 0.5), Math.round(max * 0.25), 0]

  return (
    <div className="chart-wrap">
      <div className="chart-y">
        {yTicks.map((tick, index) => (
          <span key={index}>{tick}</span>
        ))}
      </div>
      <svg
        className="line-chart"
        viewBox="0 0 462 130"
        preserveAspectRatio="none"
        role="img"
        aria-label="Certificates per month"
      >
        <defs>
          <linearGradient id="lineFill" x1="0" y1="0" x2="0" y2="1">
            <stop stopColor="#3d8cff" stopOpacity=".2" />
            <stop offset="1" stopColor="#3d8cff" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[25, 50, 75, 100, 125].map((y) => (
          <line
            key={y}
            x1="0"
            y1={y}
            x2="462"
            y2={y}
            stroke="#cfd2ec"
            strokeDasharray="3 4"
          />
        ))}
        <polygon
          points={`${points} ${coords[coords.length - 1]?.x ?? 462},130 ${coords[0]?.x ?? 0},130`}
          fill="url(#lineFill)"
        />
        <polyline
          points={points}
          fill="none"
          stroke="#3185ff"
          strokeWidth="2.2"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <div className="chart-x">
        {months.map((month, index) => (
          <span key={index}>{month.label}</span>
        ))}
      </div>
    </div>
  )
}

function BarChart({ certificates }: { certificates: Certificate[] }) {
  const groups = useMemo(() => {
    const series = lastMonths(6).map((month) => ({
      ...month,
      completed: 0,
      pending: 0,
      failed: 0,
    }))
    for (const certificate of certificates) {
      const entry = series.find(
        (month) => month.key === monthKey(new Date(certificate.created_at)),
      )
      if (!entry) continue
      if (certificate.status === "completed") entry.completed += 1
      else if (certificate.status === "failed") entry.failed += 1
      else entry.pending += 1
    }
    return series
  }, [certificates])

  const max = Math.max(1, ...groups.map((group) => group.completed + group.pending + group.failed))
  const height = (value: number) => Math.max(3, Math.round((value / max) * 100))
  const bars = [
    ["c0", "completed"],
    ["c1", "pending"],
    ["c2", "failed"],
  ] as const

  return (
    <div className="bar-chart">
      <div className="bar-plot">
        {groups.map((group) => (
          <div
            className="bar-stack"
            key={group.key}
            title={`${group.label}: ${group.completed} completed, ${group.pending} pending, ${group.failed} failed`}
          >
            {bars.map(([className, key]) =>
              group[key] > 0 ? (
                <i
                  key={key}
                  className={`bar ${className}`}
                  style={{ height: `${height(group[key])}px` }}
                />
              ) : null,
            )}
          </div>
        ))}
      </div>
      <div className="legend">
        <span>
          <i className="blue" />
          Completed
        </span>
        <span>
          <i className="cyan" />
          Pending
        </span>
        <span>
          <i className="pink" />
          Failed
        </span>
      </div>
    </div>
  )
}

function RecentCertificates({
  certificates,
  loading,
  query,
}: {
  certificates: CertificateWithBatch[]
  loading: boolean
  query: string
}) {
  const filtered = certificates.filter((certificate) =>
    `${certificate.certificate_name} ${certificate.batch_name ?? ""} ${certificate.certificate_type ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  )
  return (
    <section className="panel table-panel">
      <div className="panel-title">
        <h2>Recent Certificates</h2>
        <span>{loading ? "Loading..." : `${filtered.length} certificates`}</span>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Certificate</th>
              <th>Batch</th>
              <th>Type</th>
              <th>Status</th>
              <th>Created</th>
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, 10).map((certificate) => (
              <tr key={certificate.certificate_id}>
                <td>
                  <strong>{certificate.certificate_name}</strong>
                </td>
                <td>{certificate.batch_name ?? "—"}</td>
                <td>
                  <span className="operation">{certificate.certificate_type ?? "Pending"}</span>
                </td>
                <td>
                  <StatusPill status={certificate.status} />
                </td>
                <td>{formatDate(certificate.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!loading && !filtered.length && (
          <div className="empty-row">No certificates yet. Upload files to create your first batch.</div>
        )}
      </div>
    </section>
  )
}

function HomePage({ onNavigate }: { onNavigate: (page: Page) => void }) {
  const [query, setQuery] = useState("")
  const [certificates, setCertificates] = useState<CertificateWithBatch[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")

  useEffect(() => {
    let cancelled = false
    listCertificates()
      .then((rows) => {
        if (cancelled) return
        setCertificates(rows)
        setError("")
      })
      .catch((reason) => {
        if (!cancelled) setError(errorMessage(reason, "Unable to load certificates."))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const total = certificates.length
  const completed = certificates.filter((certificate) => certificate.status === "completed").length
  const pending = total - completed
  const rate = total ? Math.round((completed / total) * 100) : 0
  const stats = [
    { label: "Certificates", value: String(total), icon: "file" },
    { label: "Completed", value: String(completed), icon: "check" },
    { label: "Pending / Review", value: String(pending), icon: "clock" },
    { label: "Completion Rate", value: `${rate}%`, icon: "list" },
  ]

  return (
    <div className="page page-home">
      <div className="content home-content">
        <Hero />
        <div className="home-search">
          <SearchField
            value={query}
            onChange={setQuery}
            placeholder="Search certificates, batches or types..."
          />
          <button className="search-action" onClick={() => onNavigate("batches")}>
            View all
          </button>
        </div>
        <Stats items={stats} />
        <div className="chart-grid">
          <section className="panel overview-panel">
            <div className="panel-title">
              <div>
                <h2>Certificates Overview</h2>
                <p>
                  <b>{certificates.length}</b> certificates in the last 12 months
                </p>
              </div>
            </div>
            <LineChart certificates={certificates} />
          </section>
          <section className="panel status-panel">
            <div className="panel-title">
              <h2>Certificate processing status</h2>
            </div>
            <BarChart certificates={certificates} />
          </section>
        </div>
        {error && <p className="save-error">{error}</p>}
        <RecentCertificates certificates={certificates} loading={loading} query={query} />
        <div className="home-actions">
          <button className="button secondary" onClick={() => onNavigate("batches")}>
            View batches
          </button>
          <button className="button primary" onClick={() => onNavigate("upload")}>
            <Icon name="upload" size={15} /> Batch Upload
          </button>
        </div>
      </div>
    </div>
  )
}

const previewSplitStorageKey = "scanova.certificatePreviewSplit"
const previewVisibleStorageKey = "scanova.certificatePreviewVisible"
const defaultPreviewSplit = 0.4

function readStoredPreviewSplit() {
  try {
    const stored = window.localStorage.getItem(previewSplitStorageKey)
    const value = stored === null ? Number.NaN : Number(stored)
    return Number.isFinite(value) && value > 0 && value < 1 ? value : defaultPreviewSplit
  } catch {
    return defaultPreviewSplit
  }
}

function readStoredPreviewVisible() {
  try {
    return window.localStorage.getItem(previewVisibleStorageKey) !== "0"
  } catch {
    return true
  }
}

function CertificateDocumentViewer({
  certificate,
  previewUrl,
  previewLoading,
  previewFailed,
  documents,
  onSelectCertificate,
}: {
  certificate: Certificate
  previewUrl: string
  previewLoading: boolean
  previewFailed: boolean
  documents: Certificate[]
  onSelectCertificate?: (certificateId: string) => void
}) {
  const [fileListOpen, setFileListOpen] = useState(false)
  const [search, setSearch] = useState("")
  const [zoom, setZoom] = useState(100)
  const [imageFailed, setImageFailed] = useState(false)
  const path = certificate.source_file_path.toLowerCase()
  const isPdf = path.endsWith(".pdf")
  const isImage = /\.(png|jpe?g|webp|gif|bmp)$/.test(path)
  const canSwitch = Boolean(onSelectCertificate) && documents.length > 1
  const normalizedSearch = search.trim().toLowerCase()
  const visibleDocuments = normalizedSearch
    ? documents.filter((item) =>
        `${item.certificate_name} ${item.certificate_type ?? ""}`
          .toLowerCase()
          .includes(normalizedSearch),
      )
    : documents

  useEffect(() => {
    setImageFailed(false)
  }, [previewUrl])

  useEffect(() => {
    if (!fileListOpen) return
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setFileListOpen(false)
    }
    window.addEventListener("keydown", handleKeyDown)
    return () => window.removeEventListener("keydown", handleKeyDown)
  }, [fileListOpen])

  return (
    <div className="cert-preview-pane">
      <div className="doc-toolbar">
        <div className="doc-toolbar-title">
          {canSwitch ? (
            <button
              type="button"
              className="doc-title-button"
              onClick={() => setFileListOpen((open) => !open)}
              aria-expanded={fileListOpen}
              title="Browse files in this batch"
            >
              <Icon name="files" size={15} />
              <span>{certificate.certificate_name}</span>
              <em>{documents.length}</em>
            </button>
          ) : (
            <span className="doc-title" title={certificate.certificate_name}>
              <Icon name="file" size={15} />
              <span>{certificate.certificate_name}</span>
            </span>
          )}
        </div>
        <div className="doc-toolbar-actions">
          {isImage && previewUrl && !imageFailed ? (
            <>
              <button
                type="button"
                className="icon-button"
                onClick={() => setZoom((value) => Math.max(50, value - 10))}
                disabled={zoom <= 50}
                aria-label="Zoom out"
                title="Zoom out"
              >
                <Icon name="minus" size={15} />
              </button>
              <span className="doc-zoom">{zoom}%</span>
              <button
                type="button"
                className="icon-button"
                onClick={() => setZoom((value) => Math.min(200, value + 10))}
                disabled={zoom >= 200}
                aria-label="Zoom in"
                title="Zoom in"
              >
                <Icon name="plus" size={15} />
              </button>
            </>
          ) : null}
          {previewUrl ? (
            <a
              className="icon-button"
              href={previewUrl}
              target="_blank"
              rel="noreferrer"
              aria-label="Open original"
              title="Open original in a new tab"
            >
              <Icon name="external" size={15} />
            </a>
          ) : null}
        </div>
      </div>
      <div className="doc-preview-body">
        {previewUrl && isPdf ? (
          <iframe
            key={previewUrl}
            className="doc-pdf-frame"
            src={previewUrl}
            title={`${certificate.certificate_name} preview`}
          />
        ) : previewUrl && isImage && !imageFailed ? (
          <div className="doc-image-scroll">
            <img
              src={previewUrl}
              alt={certificate.certificate_name}
              style={{ width: `${zoom}%` }}
              onError={() => setImageFailed(true)}
            />
          </div>
        ) : (
          <div className="doc-placeholder">
            <Icon name="file" size={30} />
            <p>
              {previewLoading
                ? "Loading preview..."
                : previewFailed || imageFailed
                  ? "The preview could not be loaded. Open the original file instead."
                  : "Preview is not available for this file type."}
            </p>
            {previewUrl ? (
              <a className="text-button" href={previewUrl} target="_blank" rel="noreferrer">
                Open original
              </a>
            ) : null}
          </div>
        )}

        {fileListOpen && canSwitch ? (
          <div className="doc-list-overlay">
            <div className="doc-list-panel">
              <div className="doc-list-header">
                <div>
                  <span className="doc-list-eyebrow">Files in this batch</span>
                  <small>Choose a file to view it and review its fields.</small>
                </div>
                <button
                  type="button"
                  className="icon-button"
                  onClick={() => setFileListOpen(false)}
                  aria-label="Close file list"
                  title="Close file list"
                >
                  <Icon name="close" size={16} />
                </button>
              </div>
              {documents.length > 4 ? (
                <div className="doc-list-search">
                  <SearchField value={search} onChange={setSearch} placeholder="Search files..." />
                </div>
              ) : null}
              <div className="doc-list-scroll">
                {visibleDocuments.map((item) => {
                  const index = documents.findIndex(
                    (entry) => entry.certificate_id === item.certificate_id,
                  )
                  const selected = item.certificate_id === certificate.certificate_id
                  return (
                    <button
                      key={item.certificate_id}
                      type="button"
                      className={selected ? "doc-list-item selected" : "doc-list-item"}
                      onClick={() => {
                        setFileListOpen(false)
                        setSearch("")
                        if (!selected) onSelectCertificate?.(item.certificate_id)
                      }}
                    >
                      <span className="doc-list-index">{index + 1}</span>
                      <span className="doc-list-info">
                        <b title={item.certificate_name}>{item.certificate_name}</b>
                        <small>
                          {item.certificate_type || "Type pending"} · {statusLabels[item.status]}
                        </small>
                      </span>
                      {selected ? <span className="doc-list-current">Viewing</span> : null}
                    </button>
                  )
                })}
                {!visibleDocuments.length ? (
                  <div className="doc-list-empty">No files match “{search.trim()}”.</div>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}

function CertificateDetail({
  certificate,
  batchName,
  onChanged,
  onDeleted,
  documents = [],
  onSelectCertificate,
}: {
  certificate: Certificate
  batchName?: string | null
  onChanged: (certificate: Certificate) => void
  onDeleted: (certificateId: string) => void
  documents?: Certificate[]
  onSelectCertificate?: (certificateId: string) => void
}) {
  const [result, setResult] = useState<Record<string, unknown>>(certificate.result ?? {})
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState("")
  const [previewUrl, setPreviewUrl] = useState("")
  const [previewLoading, setPreviewLoading] = useState(Boolean(certificate.source_file_path))
  const [previewFailed, setPreviewFailed] = useState(false)
  const [previewVisible, setPreviewVisibleState] = useState(readStoredPreviewVisible)
  const [previewSplit, setPreviewSplitState] = useState(readStoredPreviewSplit)

  const setPreviewVisible = (next: boolean) => {
    setPreviewVisibleState(next)
    try {
      window.localStorage.setItem(previewVisibleStorageKey, next ? "1" : "0")
    } catch {
      // Ignore storage failures; the toggle still works for this visit.
    }
  }

  const setPreviewSplit = (next: number) => {
    setPreviewSplitState(next)
    try {
      window.localStorage.setItem(previewSplitStorageKey, String(next))
    } catch {
      // Ignore storage failures; the divider still works for this visit.
    }
  }

  useEffect(() => {
    setResult(certificate.result ?? {})
    setError("")
  }, [certificate])

  useEffect(() => {
    let cancelled = false
    setPreviewUrl("")
    setPreviewFailed(false)
    if (!certificate.source_file_path) {
      setPreviewLoading(false)
      return
    }
    setPreviewLoading(true)
    getCertificatePreviewUrl(certificate.source_file_path)
      .then((url) => {
        if (!cancelled) setPreviewUrl(url)
      })
      .catch(() => {
        if (!cancelled) {
          setPreviewUrl("")
          setPreviewFailed(true)
        }
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [certificate.source_file_path])

  const type = certificate.certificate_type ?? ""
  const isIelts = type.trim().toUpperCase() === "IELTS"
  const hasResult = Object.keys(result).length > 0

  const save = async () => {
    setSaving(true)
    setError("")
    try {
      const updated = await updateCertificate(certificate.certificate_id, {
        result,
      })
      onChanged({ ...certificate, ...updated })
    } catch (reason) {
      setError(errorMessage(reason, "Unable to save the certificate."))
    } finally {
      setSaving(false)
    }
  }

  const markReviewed = async () => {
    setSaving(true)
    setError("")
    try {
      const updated = await updateCertificate(certificate.certificate_id, {
        status: "completed",
      })
      onChanged({ ...certificate, ...updated })
    } catch (reason) {
      setError(errorMessage(reason, "Unable to update the status."))
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (
      !window.confirm(
        `Delete "${certificate.certificate_name}"? The stored file and extracted result will be removed.`,
      )
    )
      return
    setDeleting(true)
    setError("")
    try {
      await deleteCertificate(certificate)
      onDeleted(certificate.certificate_id)
    } catch (reason) {
      setError(errorMessage(reason, "Unable to delete the certificate."))
      setDeleting(false)
    }
  }

  const infoPane = (
    <div className="cert-info-pane">
      <div className="cert-meta-card">
        <div>
          <span>Certificate name</span>
          <b>{certificate.certificate_name}</b>
        </div>
        <div>
          <span>Certificate type</span>
          <b>{certificate.certificate_type || "Not detected"}</b>
        </div>
        <div>
          <span>Status</span>
          <b>{statusLabels[certificate.status]}</b>
        </div>
        <div>
          <span>Created</span>
          <b>{formatDate(certificate.created_at)}</b>
        </div>
      </div>
      <div className="extract-heading">
        <h4>Extracted data</h4>
      </div>
      <div className="extract-grid">
        {isIelts ? (
          <IeltsReviewGrid
            data={result}
            onChange={(key, value) => setResult((previous) => ({ ...previous, [key]: value }))}
          />
        ) : hasResult ? (
          Object.entries(result).map(([key, value]) => (
            <label key={key}>
              {readableKey(key)}
              <input
                value={typeof value === "string" ? value : JSON.stringify(value)}
                onChange={(event) =>
                  setResult((previous) => ({ ...previous, [key]: event.target.value }))
                }
              />
            </label>
          ))
        ) : (
          <p className="validation-summary">
            No extracted data is available for this certificate. OCR may have failed; set the type
            to IELTS to edit the standard fields.
          </p>
        )}
      </div>
      <div className="cert-info-footer">
        {error && <p className="save-error">{error}</p>}
        <button className="button primary" onClick={save} disabled={saving || deleting}>
          {saving ? "Saving..." : "Save changes"}
        </button>
      </div>
    </div>
  )

  return (
    <div className="cert-detail">
      <div className="cert-detail-header">
        <div>
          <h2>{certificate.certificate_name}</h2>
          <p>
            {batchName ? `Batch: ${batchName} · ` : ""}
            Updated {formatDate(certificate.updated_at)}
          </p>
        </div>
        <div className="detail-actions">
          <StatusPill status={certificate.status} />
          {certificate.status === "needs_review" && (
            <button
              className="button secondary small"
              onClick={markReviewed}
              disabled={saving || deleting}
            >
              Mark reviewed
            </button>
          )}
          <button
            className="icon-button danger"
            onClick={remove}
            disabled={deleting}
            aria-label="Delete certificate"
            title="Delete certificate"
          >
            <Icon name="trash" size={17} />
          </button>
        </div>
      </div>
      <div className="cert-detail-body">
        <div className="cert-detail-bar">
          <h3>Certificate details</h3>
          <button
            type="button"
            className="button secondary small"
            onClick={() => setPreviewVisible(!previewVisible)}
            aria-expanded={previewVisible}
          >
            <Icon name={previewVisible ? "panelHide" : "panelShow"} size={14} />
            {previewVisible ? "Hide preview" : "Show preview"}
          </button>
        </div>
        <div className="cert-split-workspace">
          {previewVisible ? (
            <ResizableSplit
              fraction={previewSplit}
              onFractionChange={setPreviewSplit}
              ariaLabel="Resize certificate preview"
              left={
                <CertificateDocumentViewer
                  certificate={certificate}
                  previewUrl={previewUrl}
                  previewLoading={previewLoading}
                  previewFailed={previewFailed}
                  documents={documents}
                  onSelectCertificate={onSelectCertificate}
                />
              }
              right={infoPane}
            />
          ) : (
            <div className="cert-info-only">{infoPane}</div>
          )}
        </div>
      </div>
    </div>
  )
}

type BatchCounts = {
  total: number
  completed: number
  processing: number
  needs_review: number
  failed: number
}

function countByBatch(certificates: Certificate[]) {
  const map = new Map<string, BatchCounts>()
  for (const certificate of certificates) {
    const counts =
      map.get(certificate.batch_id) ?? {
        total: 0,
        completed: 0,
        processing: 0,
        needs_review: 0,
        failed: 0,
      }
    counts.total += 1
    if (certificate.status === "completed") counts.completed += 1
    else if (certificate.status === "failed") counts.failed += 1
    else if (certificate.status === "needs_review") counts.needs_review += 1
    else counts.processing += 1
    map.set(certificate.batch_id, counts)
  }
  return map
}

function BatchesPage() {
  const [batches, setBatches] = useState<Batch[]>([])
  const [certificates, setCertificates] = useState<CertificateWithBatch[]>([])
  const [selectedBatchId, setSelectedBatchId] = useState<string | null>(null)
  const [selectedCertId, setSelectedCertId] = useState<string | null>(null)
  const [expandedBatchIds, setExpandedBatchIds] = useState<string[]>([])
  const [query, setQuery] = useState("")
  const [status, setStatus] = useState("All")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    Promise.all([listBatches(), listCertificates()])
      .then(([batchRows, certRows]) => {
        setBatches(batchRows)
        setCertificates(certRows)
        setSelectedBatchId((current) =>
          current && batchRows.some((row) => row.batch_id === current)
            ? current
            : batchRows[0]?.batch_id ?? null,
        )
        setSelectedCertId((current) =>
          current && certRows.some((row) => row.certificate_id === current) ? current : null,
        )
        setExpandedBatchIds((previous) => {
          const valid = previous.filter((id) => batchRows.some((row) => row.batch_id === id))
          if (valid.length) return valid
          const first = batchRows[0]?.batch_id
          return first ? [first] : []
        })
        setError("")
      })
      .catch((reason) => setError(errorMessage(reason, "Unable to load batches.")))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const countsByBatch = useMemo(() => countByBatch(certificates), [certificates])

  const filteredBatches = useMemo(
    () =>
      batches.filter(
        (batch) =>
          (status === "All" || batch.status === status) &&
          batch.batch_name.toLowerCase().includes(query.toLowerCase()),
      ),
    [batches, query, status],
  )

  const certsByBatch = useMemo(() => {
    const map = new Map<string, CertificateWithBatch[]>()
    for (const certificate of certificates) {
      const list = map.get(certificate.batch_id) ?? []
      list.push(certificate)
      map.set(certificate.batch_id, list)
    }
    for (const list of map.values()) {
      list.sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0))
    }
    return map
  }, [certificates])

  const selectedBatch = batches.find((batch) => batch.batch_id === selectedBatchId) ?? null
  const batchCertificates = selectedBatch ? certsByBatch.get(selectedBatch.batch_id) ?? [] : []
  const selectedCert =
    batchCertificates.find((certificate) => certificate.certificate_id === selectedCertId) ?? null
  const counts = selectedBatch
    ? countsByBatch.get(selectedBatch.batch_id) ?? {
        total: 0,
        completed: 0,
        processing: 0,
        needs_review: 0,
        failed: 0,
      }
    : null

  const toggleBatch = (batchId: string) => {
    setSelectedBatchId(batchId)
    setSelectedCertId(null)
    setExpandedBatchIds((previous) =>
      previous.includes(batchId)
        ? previous.filter((id) => id !== batchId)
        : [...previous, batchId],
    )
  }

  const openCertificate = (batchId: string, certificateId: string) => {
    setSelectedBatchId(batchId)
    setSelectedCertId(certificateId)
    setExpandedBatchIds((previous) =>
      previous.includes(batchId) ? previous : [...previous, batchId],
    )
  }

  const handleCertChanged = (updated: Certificate) => {
    setCertificates((rows) =>
      rows.map((row) =>
        row.certificate_id === updated.certificate_id ? { ...row, ...updated } : row,
      ),
    )
  }

  const handleCertDeleted = (certificateId: string) => {
    setCertificates((rows) => rows.filter((row) => row.certificate_id !== certificateId))
    setSelectedCertId((current) => (current === certificateId ? null : current))
  }

  const handleDeleteBatch = async (batch: Batch) => {
    if (
      !window.confirm(
        `Delete batch "${batch.batch_name}" and all of its certificates? This cannot be undone.`,
      )
    )
      return
    setDeletingId(batch.batch_id)
    setError("")
    try {
      await deleteBatch(batch)
      const remaining = batches.filter((row) => row.batch_id !== batch.batch_id)
      setBatches(remaining)
      setCertificates((rows) => rows.filter((row) => row.batch_id !== batch.batch_id))
      setExpandedBatchIds((previous) => previous.filter((id) => id !== batch.batch_id))
      setSelectedBatchId((current) =>
        current === batch.batch_id ? remaining[0]?.batch_id ?? null : current,
      )
      setSelectedCertId(null)
    } catch (reason) {
      setError(errorMessage(reason, "Unable to delete the batch."))
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <div className="page jobs-page">
      <div className="jobs-layout">
        <aside className="jobs-sidebar">
          <div className="sidebar-heading">
            <h1>Batches</h1>
            <button onClick={load} aria-label="Refresh batches" title="Refresh">
              <Icon name="refresh" size={16} />
            </button>
          </div>
          <SearchField value={query} onChange={setQuery} placeholder="Search batches..." />
          <div className="filters single">
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
              aria-label="Batch status"
            >
              <option>All</option>
              {batchStatuses.map((value) => (
                <option key={value} value={value}>
                  {statusLabels[value]}
                </option>
              ))}
            </select>
          </div>
          <div className="status-legend">
            <span>{loading ? "Loading..." : `${filteredBatches.length} batches`}</span>
          </div>
          <div className="job-items batch-tree">
            {filteredBatches.map((batch) => {
              const batchCounts = countsByBatch.get(batch.batch_id)
              const expanded = expandedBatchIds.includes(batch.batch_id)
              const batchCerts = certsByBatch.get(batch.batch_id) ?? []
              return (
                <div className="batch-group" key={batch.batch_id}>
                  <button
                    className={
                      selectedBatchId === batch.batch_id && !selectedCertId
                        ? "job-item selected"
                        : "job-item"
                    }
                    onClick={() => toggleBatch(batch.batch_id)}
                    aria-expanded={expanded}
                  >
                    <span>
                      <StatusPill status={batch.status} />
                      <b>{batch.batch_name}</b>
                      <small>
                        {batchCounts?.total ?? 0} certificates · {batchCounts?.completed ?? 0}{" "}
                        completed
                        {batchCounts?.failed ? ` · ${batchCounts.failed} failed` : ""}
                      </small>
                    </span>
                    <span className={expanded ? "chevron open" : "chevron"}>
                      <Icon name="chevron" size={16} />
                    </span>
                  </button>
                  {expanded && (
                    <div className="batch-cert-sublist">
                      {batchCerts.map((certificate) => (
                        <button
                          key={certificate.certificate_id}
                          className={
                            selectedCertId === certificate.certificate_id
                              ? "batch-cert-subitem selected"
                              : "batch-cert-subitem"
                          }
                          onClick={() => openCertificate(batch.batch_id, certificate.certificate_id)}
                        >
                          <StatusPill status={certificate.status} />
                          <span>
                            <b>{certificate.certificate_name}</b>
                            <small>{certificate.certificate_type ?? "Type pending"}</small>
                          </span>
                        </button>
                      ))}
                      {!batchCerts.length && (
                        <div className="batch-cert-empty">This batch has no certificates.</div>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
            {!loading && !filteredBatches.length && (
              <div className="empty-list">No batches found.</div>
            )}
            {error && !selectedBatch && <div className="empty-list">{error}</div>}
          </div>
        </aside>
        <section className="job-detail">
          {selectedBatch && counts ? (
            <>
              <header>
                <div>
                  <h2>{selectedBatch.batch_name}</h2>
                  <p>
                    Created {formatDate(selectedBatch.created_at)} · Updated{" "}
                    {formatDate(selectedBatch.updated_at)}
                  </p>
                </div>
                <div className="detail-actions">
                  <StatusPill status={selectedBatch.status} />
                  <button
                    className="icon-button danger"
                    onClick={() => handleDeleteBatch(selectedBatch)}
                    disabled={deletingId === selectedBatch.batch_id}
                    aria-label="Delete batch"
                    title="Delete batch"
                  >
                    <Icon name="trash" size={17} />
                  </button>
                </div>
              </header>
              <div className="detail-body">
                {error && <p className="save-error">{error}</p>}
                <div className="batch-summary">
                  <span>
                    <small>Certificates</small>
                    <b>{counts.total}</b>
                  </span>
                  <span>
                    <small>Completed</small>
                    <b>{counts.completed}</b>
                  </span>
                  <span>
                    <small>Processing</small>
                    <b>{counts.processing}</b>
                  </span>
                  <span>
                    <small>Needs review</small>
                    <b>{counts.needs_review}</b>
                  </span>
                  <span>
                    <small>Failed</small>
                    <b>{counts.failed}</b>
                  </span>
                </div>
                {selectedCert ? (
                  <div className="batch-cert-detail">
                    <CertificateDetail
                      key={selectedCert.certificate_id}
                      certificate={selectedCert}
                      batchName={selectedBatch.batch_name}
                      documents={batchCertificates}
                      onSelectCertificate={(certificateId) => setSelectedCertId(certificateId)}
                      onChanged={handleCertChanged}
                      onDeleted={handleCertDeleted}
                    />
                  </div>
                ) : (
                  <div className="batch-hint">
                    <Icon name="file" size={22} />
                    <p>
                      {batchCertificates.length
                        ? "Choose a certificate under this batch in the left panel to view and edit its details."
                        : "This batch has no certificates yet."}
                    </p>
                  </div>
                )}
              </div>
            </>
          ) : (
            <div className="detail-empty">
              <span className="empty-icon">
                <Icon name="file" size={30} />
              </span>
              <h2>Choose a batch</h2>
              <p>
                {loading
                  ? "Loading batches..."
                  : "Select a batch on the left, then expand it to open its certificates."}
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}

const allowedFilePattern = /\.(pdf|png|jpe?g|webp)$/i
const maxFileSize = 15 * 1024 * 1024
const ignoredFileNames = new Set([".ds_store", "thumbs.db", "desktop.ini"])
const ignoredDirectoryNames = new Set(["__macosx"])

type UploadItemStatus =
  | "queued"
  | "uploading"
  | "ocr"
  | "extracting"
  | "completed"
  | "needs_review"
  | "failed"

type UploadItem = {
  id: string
  file: File
  relativePath: string
  status: UploadItemStatus
  message?: string
}

type IncomingUpload = {
  file: File
  relativePath: string
}

type WebkitDataTransferItem = DataTransferItem & {
  webkitGetAsEntry?: () => FileSystemEntry | null
}

function isIgnoredName(name: string) {
  return name.startsWith(".") || ignoredFileNames.has(name.toLowerCase())
}

function isSupportedUpload(file: File) {
  return !isIgnoredName(file.name) && allowedFilePattern.test(file.name) && file.size <= maxFileSize
}

function relativePathOf(file: File) {
  return (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name
}

function readEntry(entry: FileSystemEntry, parentPath = ""): Promise<IncomingUpload[]> {
  if (isIgnoredName(entry.name)) return Promise.resolve([])
  const relativePath = parentPath ? `${parentPath}/${entry.name}` : entry.name
  if (entry.isFile) {
    return new Promise((resolve) => {
      ;(entry as FileSystemFileEntry).file(
        (file) => resolve([{ file, relativePath }]),
        () => resolve([]),
      )
    })
  }
  if (!entry.isDirectory || ignoredDirectoryNames.has(entry.name.toLowerCase())) {
    return Promise.resolve([])
  }
  const reader = (entry as FileSystemDirectoryEntry).createReader()
  const readBatch = () =>
    new Promise<FileSystemEntry[]>((resolve) => {
      reader.readEntries(
        (entries) => resolve(entries),
        () => resolve([]),
      )
    })
  return (async () => {
    const children: FileSystemEntry[] = []
    for (;;) {
      const batch = await readBatch()
      if (!batch.length) break
      children.push(...batch)
    }
    const nested = await Promise.all(children.map((child) => readEntry(child, relativePath)))
    return nested.flat()
  })()
}

function readDroppedEntries(dataTransfer: DataTransfer): Promise<IncomingUpload[]> | null {
  const entries = Array.from(dataTransfer.items || [])
    .filter((item) => item.kind === "file")
    .map((item) => (item as WebkitDataTransferItem).webkitGetAsEntry?.() || null)
    .filter((entry): entry is FileSystemEntry => entry !== null)
  if (!entries.length) return null
  return Promise.all(entries.map((entry) => readEntry(entry))).then((groups) => groups.flat())
}

const uploadStatusLabels: Record<UploadItemStatus, string> = {
  queued: "Queued",
  uploading: "Uploading",
  ocr: "Reading & scanning (OCR)",
  extracting: "Extracting fields",
  completed: "Completed",
  needs_review: "Needs review",
  failed: "Failed",
}

function defaultBatchName() {
  const now = new Date()
  return `Batch ${now.toLocaleDateString("en-CA")} ${now.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  })}`
}

function UploadPage({
  userId,
  onNavigate,
}: {
  userId: string
  onNavigate: (page: Page) => void
}) {
  const [batchName, setBatchName] = useState(defaultBatchName)
  const [items, setItems] = useState<UploadItem[]>([])
  const [dragging, setDragging] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const folderInputRef = useRef<HTMLInputElement | null>(null)
  const runningRef = useRef(false)
  const [finished, setFinished] = useState<{
    batchId: string
    name: string
    completed: number
    needsReview: number
    failed: number
  } | null>(null)
  const [review, setReview] = useState<{
    batchId: string
    batchName: string
    certificates: Certificate[]
    selectedId: string | null
  } | null>(null)
  const [reviewLoading, setReviewLoading] = useState(false)
  const [reviewError, setReviewError] = useState("")

  const updateItem = (id: string, patch: Partial<UploadItem>) => {
    setItems((previous) => previous.map((item) => (item.id === id ? { ...item, ...patch } : item)))
  }

  const addIncoming = (incoming: IncomingUpload[]) => {
    if (running || runningRef.current) return
    if (!incoming.length) {
      setNotice("No supported files found in the selected folder.")
      return
    }
    const accepted: UploadItem[] = []
    let skipped = 0
    for (const { file, relativePath } of incoming) {
      if (!isSupportedUpload(file)) {
        skipped += 1
        continue
      }
      accepted.push({ id: crypto.randomUUID(), file, relativePath, status: "queued" })
    }
    if (accepted.length) {
      setItems((previous) => [...previous, ...accepted])
      setFinished(null)
    }
    setNotice(
      skipped
        ? `Skipped ${skipped} unsupported file${skipped === 1 ? "" : "s"} — only PDF, PNG, JPG or WEBP files up to 15 MB are added.`
        : accepted.length
          ? ""
          : "No supported files found in the selected folder.",
    )
  }

  const addFiles = (list: FileList | File[]) => {
    addIncoming(Array.from(list, (file) => ({ file, relativePath: relativePathOf(file) })))
  }

  const addDropped = async (dataTransfer: DataTransfer) => {
    if (running || runningRef.current) return
    const fallback = dataTransfer.files?.length
      ? Array.from(dataTransfer.files, (file) => ({ file, relativePath: relativePathOf(file) }))
      : []
    const entriesPromise = readDroppedEntries(dataTransfer)
    if (!entriesPromise) {
      addIncoming(fallback)
      return
    }
    const incoming = await entriesPromise.catch(() => [])
    addIncoming(incoming.length ? incoming : fallback)
  }

  const removeItem = (id: string) => {
    if (!running) setItems((previous) => previous.filter((item) => item.id !== id))
  }

  const reset = () => {
    setItems([])
    setBatchName(defaultBatchName())
    setError("")
    setNotice("")
    setFinished(null)
    setReview(null)
    setReviewError("")
    setReviewLoading(false)
  }

  const openReview = async (batchId: string, batchName: string) => {
    setReviewLoading(true)
    setReviewError("")
    try {
      const certificates = await listCertificatesByBatch(batchId)
      setReview({
        batchId,
        batchName,
        certificates,
        selectedId: certificates[0]?.certificate_id ?? null,
      })
    } catch (reason) {
      setReviewError(errorMessage(reason, "Unable to load the batch certificates."))
    } finally {
      setReviewLoading(false)
    }
  }

  const reviewCertificateChanged = (updated: Certificate) => {
    setReview((previous) =>
      previous
        ? {
            ...previous,
            certificates: previous.certificates.map((certificate) =>
              certificate.certificate_id === updated.certificate_id ? updated : certificate,
            ),
          }
        : previous,
    )
  }

  const reviewCertificateDeleted = (certificateId: string) => {
    setReview((previous) => {
      if (!previous) return previous
      const removedIndex = previous.certificates.findIndex(
        (certificate) => certificate.certificate_id === certificateId,
      )
      const certificates = previous.certificates.filter(
        (certificate) => certificate.certificate_id !== certificateId,
      )
      const selectedStillExists = certificates.some(
        (certificate) => certificate.certificate_id === previous.selectedId,
      )
      const nextIndex = Math.min(
        removedIndex < 0 ? 0 : removedIndex,
        Math.max(certificates.length - 1, 0),
      )
      return {
        ...previous,
        certificates,
        selectedId: selectedStillExists
          ? previous.selectedId
          : certificates[nextIndex]?.certificate_id ?? null,
      }
    })
  }

  const doneCount = items.filter(
    (item) => item.status === "completed" || item.status === "needs_review" || item.status === "failed",
  ).length
  const currentItem = items.find(
    (item) => item.status === "uploading" || item.status === "ocr" || item.status === "extracting",
  )

  const runBatch = async () => {
    if (running || runningRef.current || !items.length || !batchName.trim() || !userId) return
    runningRef.current = true
    setRunning(true)
    setError("")
    setNotice("")
    setFinished(null)
    setItems((previous) =>
      previous.map((item) => ({ ...item, status: "queued", message: undefined })),
    )

    let batch: Batch
    try {
      batch = await createBatch(batchName, userId)
    } catch (reason) {
      setError(errorMessage(reason, "Unable to create the batch."))
      runningRef.current = false
      setRunning(false)
      return
    }

    let completedCount = 0
    let needsReviewCount = 0
    let failedCount = 0
    let batchStarted = false

    for (const item of items) {
      const certificateId = crypto.randomUUID()
      const certificateName = item.file.name.replace(/\.[^.]+$/, "") || item.file.name
      const path = certificateStoragePath(userId, batch.batch_id, certificateId, item.file.name)

      try {
        await createCertificateRecord({
          certificate_id: certificateId,
          user_id: userId,
          batch_id: batch.batch_id,
          certificate_name: certificateName,
          source_file_path: path,
        })
      } catch (reason) {
        failedCount += 1
        updateItem(item.id, {
          status: "failed",
          message: errorMessage(reason, "Could not create the certificate record."),
        })
        continue
      }

      try {
        updateItem(item.id, { status: "uploading" })
        await uploadCertificateFile(path, item.file)

        if (!batchStarted) {
          batchStarted = true
          await updateBatchStatus(batch.batch_id, "processing")
        }

        updateItem(item.id, { status: "ocr" })
        await updateCertificate(certificateId, { status: "processing" })

        // The backend runs OCR and field extraction in one request; switch the
        // displayed stage by estimate so the user can see both steps.
        const extractionPromise = extractCertificate(item.file)
        const stageTimer = setTimeout(() => {
          updateItem(item.id, { status: "extracting" })
        }, 8000)
        const extraction = await extractionPromise.finally(() => clearTimeout(stageTimer))
        const result = extraction.fields ?? {}
        const certificateType = readCertificateType(result)
        const status: CertificateStatus = extraction.validation?.needs_review
          ? "needs_review"
          : "completed"
        await updateCertificate(certificateId, { status, result, certificate_type: certificateType })
        updateItem(item.id, { status })
        if (status === "needs_review") needsReviewCount += 1
        else completedCount += 1
      } catch (reason) {
        failedCount += 1
        updateItem(item.id, {
          status: "failed",
          message: errorMessage(reason, "OCR could not process this file."),
        })
        try {
          await updateCertificate(certificateId, { status: "failed" })
        } catch {
          // Best effort: the certificate row already exists and stays visible in the batch.
        }
      }
    }

    try {
      await updateBatchStatus(
        batch.batch_id,
        completedCount + needsReviewCount === 0 ? "failed" : "completed",
      )
    } catch (reason) {
      setError(errorMessage(reason, "The batch finished but its final status could not be saved."))
    }

    setFinished({
      batchId: batch.batch_id,
      name: batch.batch_name,
      completed: completedCount,
      needsReview: needsReviewCount,
      failed: failedCount,
    })
    runningRef.current = false
    setRunning(false)
    // Go straight to the review screen once the batch has finished processing.
    await openReview(batch.batch_id, batch.batch_name)
  }

  if (review) {
    const selectedIndex = review.certificates.findIndex(
      (certificate) => certificate.certificate_id === review.selectedId,
    )
    const currentIndex = selectedIndex >= 0 ? selectedIndex : 0
    const currentReview = review.certificates[currentIndex]
    return (
      <div className="page processing-page">
        <div className="content processing-content">
          <div className="processing-heading">
            <div>
              <span>Review</span>
              <h1>Batch Upload</h1>
            </div>
            <span className="draft-badge">
              {review.certificates.length
                ? `${currentIndex + 1} of ${review.certificates.length}`
                : "0 certificates"}
            </span>
          </div>
          <section className="workflow-card review-card">
            <div className="review-toolbar">
              <div>
                <b>{review.batchName}</b>
                <small>
                  Check the extracted data and edit if needed. Use the file list in the preview to
                  switch files.
                </small>
              </div>
              <div className="detail-actions">
                <button className="button secondary small" onClick={() => setReview(null)}>
                  Back
                </button>
              </div>
            </div>
            {currentReview ? (
              <div className="batch-cert-detail review-cert">
                <CertificateDetail
                  key={currentReview.certificate_id}
                  certificate={currentReview}
                  batchName={review.batchName}
                  documents={review.certificates}
                  onSelectCertificate={(certificateId) =>
                    setReview((previous) =>
                      previous ? { ...previous, selectedId: certificateId } : previous,
                    )
                  }
                  onChanged={reviewCertificateChanged}
                  onDeleted={reviewCertificateDeleted}
                />
              </div>
            ) : (
              <div className="batch-hint">
                <Icon name="file" size={22} />
                <p>No certificates left in this batch to review.</p>
              </div>
            )}
            <div className="review-footer">
              <span>
                {review.certificates.length} certificate
                {review.certificates.length === 1 ? "" : "s"} in this batch
              </span>
              <button className="button primary small" onClick={reset}>
                Done
              </button>
            </div>
          </section>
        </div>
      </div>
    )
  }

  return (
    <div className="page processing-page">
      <div className="content processing-content">
        <div className="processing-heading">
          <div>
            <span>Upload</span>
            <h1>Batch Upload</h1>
          </div>
          <span className="draft-badge">
            {items.length} file{items.length === 1 ? "" : "s"} selected
          </span>
        </div>
        <section className="workflow-card upload-card">
          <div className="job-form">
            <label className="full">
              Batch name <em>*</em>
              <input
                value={batchName}
                onChange={(event) => setBatchName(event.target.value)}
                disabled={running}
                placeholder="e.g. IELTS intake May"
              />
            </label>
          </div>
          <div className="upload-stage">
            <label
              className={`dropzone ${dragging ? "dragging" : ""} ${items.length ? "compact" : ""}`}
              onDragOver={(event: DragEvent) => {
                event.preventDefault()
                if (!running) setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event: DragEvent) => {
                event.preventDefault()
                setDragging(false)
                if (!running) void addDropped(event.dataTransfer)
              }}
            >
              <input
                type="file"
                multiple
                accept=".pdf,.png,.jpg,.jpeg,.webp"
                disabled={running}
                onChange={(event: ChangeEvent<HTMLInputElement>) => {
                  if (event.target.files?.length) addFiles(event.target.files)
                  event.target.value = ""
                }}
              />
              <span className="upload-icon">
                <Icon name="upload" size={items.length ? 24 : 34} />
              </span>
              <h2>{items.length ? "Add more files or folders" : "Upload English certificates"}</h2>
              <p>Drag and drop files or a folder here, or click to browse.</p>
              <small>
                PDF, PNG, JPG or WEBP · Maximum 15 MB per file · Every upload becomes one
                batch
              </small>
            </label>

            <div className="upload-options">
              <button
                type="button"
                className="button secondary small"
                disabled={running}
                onClick={() => folderInputRef.current?.click()}
              >
                <Icon name="folder" size={14} /> Choose folder
              </button>
              <span>Supported PDF or image files are added; other files in the folder are skipped automatically.</span>
            </div>
            <input
              ref={(input) => {
                folderInputRef.current = input
                if (input) {
                  input.setAttribute("webkitdirectory", "")
                  input.setAttribute("directory", "")
                }
              }}
              type="file"
              multiple
              hidden
              disabled={running}
              onChange={(event: ChangeEvent<HTMLInputElement>) => {
                const files = event.target.files
                if (files?.length) {
                  addIncoming(
                    Array.from(files, (file) => ({ file, relativePath: relativePathOf(file) })),
                  )
                } else {
                  setNotice("No supported files found in the selected folder.")
                }
                event.target.value = ""
              }}
            />

            {items.length > 0 && (
              <div className="file-queue">
                {items.map((item) => (
                  <div className="queue-item" key={item.id}>
                    <span className="queue-icon">
                      <Icon name="file" size={16} />
                    </span>
                    <div className="queue-info">
                      <b title={item.relativePath}>{item.relativePath}</b>
                      <small>{(item.file.size / 1024 / 1024).toFixed(2)} MB</small>
                    </div>
                    {item.status === "queued" && (
                      <button
                        type="button"
                        className="icon-button"
                        onClick={() => removeItem(item.id)}
                        disabled={running}
                        aria-label={`Remove ${item.relativePath}`}
                      >
                        <Icon name="close" size={15} />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}

            {notice && <p className="upload-note">{notice}</p>}
            {error && <p className="save-error">{error}</p>}
            {reviewError && <p className="save-error">{reviewError}</p>}
            {running && (
              <div className="extracting">
                <span>
                  <Icon name="spark" />
                  {currentItem
                    ? `${uploadStatusLabels[currentItem.status]} · ${currentItem.relativePath}`
                    : "Finishing batch..."}
                </span>
                <i>
                  <b />
                </i>
              </div>
            )}
          </div>
        </section>
        <div className="workflow-actions">
          <span />
          <span>
            {running
              ? `${doneCount}/${items.length} done`
              : items.length
                ? `${items.length} file${items.length === 1 ? "" : "s"} ready`
                : "Choose at least one file"}
          </span>
          <button
            className="button primary"
            disabled={running || reviewLoading || !items.length || !batchName.trim()}
            onClick={() => {
              if (finished && !running) {
                void openReview(finished.batchId, finished.name)
              } else {
                void runBatch()
              }
            }}
          >
            {running
              ? "Processing..."
              : reviewLoading
                ? "Loading..."
                : finished
                  ? "Review files"
                  : "Upload & process batch"}
          </button>
        </div>
      </div>
    </div>
  )
}

function AdminPage({ currentUserId }: { currentUserId: string }) {
  const [users, setUsers] = useState<UserWithRoles[]>([])
  const [query, setQuery] = useState("")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [busyId, setBusyId] = useState<string | null>(null)

  const load = useCallback(() => {
    setLoading(true)
    listUsersWithRoles()
      .then((rows) => {
        setUsers(rows)
        setError("")
      })
      .catch((reason) => setError(errorMessage(reason, "Unable to load users.")))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const toggleAdmin = async (user: UserWithRoles) => {
    const hasAdmin = user.roles.includes("admin")
    setBusyId(user.user_id)
    setError("")
    try {
      await setUserRole(user.user_id, "admin", !hasAdmin)
      setUsers((previous) =>
        previous.map((row) =>
          row.user_id === user.user_id
            ? { ...row, roles: hasAdmin ? ["user"] : ["admin", "user"] }
            : row,
        ),
      )
    } catch (reason) {
      setError(errorMessage(reason, "Unable to update the role."))
    } finally {
      setBusyId(null)
    }
  }

  const filtered = users.filter((user) =>
    `${user.email} ${user.username ?? ""} ${user.full_name ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  )

  return (
    <div className="page">
      <div className="content admin-content">
        <div className="processing-heading">
          <div>
            <span>Administration</span>
            <h1>Users &amp; roles</h1>
          </div>
          <button className="button secondary small" onClick={load} disabled={loading}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        </div>
        <div className="admin-toolbar">
          <SearchField value={query} onChange={setQuery} placeholder="Search users..." />
          <span>{loading ? "Loading..." : `${filtered.length} users`}</span>
        </div>
        <section className="panel table-panel">
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>User</th>
                  <th>Email</th>
                  <th>Roles</th>
                  <th>Joined</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((user) => {
                  const hasAdmin = user.roles.includes("admin")
                  const isSelf = user.user_id === currentUserId
                  return (
                    <tr key={user.user_id}>
                      <td>
                        <strong>{user.full_name || user.username || "—"}</strong>
                        {user.username ? <small className="table-sub"> @{user.username}</small> : null}
                      </td>
                      <td>{user.email}</td>
                      <td>
                        <span className="role-tags">
                          {user.roles.map((role) => (
                            <span key={role} className={`role-tag ${role}`}>
                              {role}
                            </span>
                          ))}
                        </span>
                      </td>
                      <td>{formatDate(user.created_at)}</td>
                      <td>
                        <button
                          className={`button small ${hasAdmin ? "secondary" : "primary"}`}
                          disabled={busyId === user.user_id || isSelf}
                          title={isSelf ? "You cannot change your own admin role" : undefined}
                          onClick={() => toggleAdmin(user)}
                        >
                          {busyId === user.user_id
                            ? "Saving..."
                            : hasAdmin
                              ? "Revoke admin"
                              : "Make admin"}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {!loading && !filtered.length && <div className="empty-row">No users found.</div>}
          {error && <div className="empty-row">{error}</div>}
        </section>
        <p className="admin-note">
          Every account gets the <b>user</b> role on sign-up. Grant <b>admin</b> here to let
          someone view all batches and certificates, manage roles and delete records.
        </p>
      </div>
    </div>
  )
}

function AuthGate() {
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [username, setUsername] = useState("")
  const [mode, setMode] = useState<"signIn" | "signUp">("signIn")
  const [message, setMessage] = useState("")
  const [submitting, setSubmitting] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setSubmitting(true)
    setMessage("")
    const response =
      mode === "signIn"
        ? await supabase.auth.signInWithPassword({ email, password })
        : await supabase.auth.signUp({
            email,
            password,
            options: {
              emailRedirectTo: window.location.origin,
              data: { username: username.trim() || undefined },
            },
          })
    setSubmitting(false)
    if (response.error) return setMessage(response.error.message)
    if (!response.data.session) {
      setMessage("Check your email to confirm your account, then sign in.")
    }
  }

  return (
    <main className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <span className="brand-mark">ϟ</span>
        <h1>Welcome to SCANOVA</h1>
        <p>Sign in to keep your certificates private.</p>
        <label>
          Email
          <input
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </label>
        {mode === "signUp" && (
          <label>
            Username (optional)
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="Defaults to your email name"
            />
          </label>
        )}
        <label>
          Password
          <input
            type="password"
            minLength={6}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        {message && <p className="auth-message">{message}</p>}
        <button className="button primary" disabled={submitting}>
          {submitting
            ? "Please wait..."
            : mode === "signIn"
              ? "Sign in"
              : "Create account"}
        </button>
        <button
          type="button"
          className="text-button"
          onClick={() => {
            setMode(mode === "signIn" ? "signUp" : "signIn")
            setMessage("")
          }}
        >
          {mode === "signIn"
            ? "New here? Create an account"
            : "Already have an account? Sign in"}
        </button>
      </form>
    </main>
  )
}

function getPageFromHash(): Page {
  const page = window.location.hash.replace(/^#\/?/, "").split("?")[0] as Page
  return pages.includes(page) ? page : "home"
}

export default function App() {
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  const [roles, setRoles] = useState<RoleName[]>([])
  const [page, setPage] = useState<Page>(getPageFromHash)

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => setSession(data.session))
    const { data: subscription } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
    })
    return () => subscription.subscription.unsubscribe()
  }, [])

  useEffect(() => {
    const update = () => setPage(getPageFromHash())
    window.addEventListener("hashchange", update)
    return () => window.removeEventListener("hashchange", update)
  }, [])

  const userId = session?.user.id
  useEffect(() => {
    if (!userId) {
      setRoles([])
      return
    }
    let cancelled = false
    getCurrentUserRoles()
      .then((nextRoles) => {
        if (!cancelled) setRoles(nextRoles)
      })
      .catch(() => {
        if (!cancelled) setRoles([])
      })
    return () => {
      cancelled = true
    }
  }, [userId])

  const isAdmin = roles.includes("admin")

  const navigate = useCallback(
    (next: Page) => {
      if (next === "admin" && !isAdmin) return
      window.location.hash = `/${next}`
      setPage(next)
      window.scrollTo({ top: 0, behavior: "smooth" })
    },
    [isAdmin],
  )

  const signOut = useCallback(async () => {
    await supabase.auth.signOut()
    setPage("home")
    window.location.hash = "/home"
  }, [])

  const content = useMemo(() => {
    if (!session) return null
    if (page === "batches") return <BatchesPage />
    if (page === "upload")
      return <UploadPage userId={session.user.id} onNavigate={navigate} />
    if (page === "admin" && isAdmin) return <AdminPage currentUserId={session.user.id} />
    return <HomePage onNavigate={navigate} />
  }, [page, isAdmin, session, navigate])

  if (session === undefined) {
    return (
      <main className="auth-page">
        <p className="auth-loading">Loading SCANOVA...</p>
      </main>
    )
  }

  if (!session) return <AuthGate />

  const metadata = session.user.user_metadata as
    | { username?: string; full_name?: string }
    | undefined
  const displayName = metadata?.full_name || metadata?.username || ""

  return (
    <AppShell
      page={page === "admin" && !isAdmin ? "home" : page}
      onNavigate={navigate}
      isAdmin={isAdmin}
      email={session.user.email ?? ""}
      displayName={displayName}
      onSignOut={signOut}
    >
      {content}
    </AppShell>
  )
}
