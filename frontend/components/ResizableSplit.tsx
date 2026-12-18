import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react"

export const DIVIDER_WIDTH = 10
export const DEFAULT_SPLIT_FRACTION = 0.4
export const MIN_PREVIEW_WIDTH = 260
export const MIN_INFO_WIDTH = 380

export function clampSplitFraction(fraction: number, width: number) {
  const available = Math.max(0, width - DIVIDER_WIDTH)
  if (!Number.isFinite(fraction) || available <= 0) return DEFAULT_SPLIT_FRACTION
  const min = Math.min(1, MIN_PREVIEW_WIDTH / available)
  const max = Math.max(0, 1 - MIN_INFO_WIDTH / available)
  if (min > max) return DEFAULT_SPLIT_FRACTION
  return Math.min(max, Math.max(min, fraction))
}

function keyboardStep(key: string, fraction: number, width: number) {
  if (key === "ArrowLeft") return clampSplitFraction(fraction - 0.05, width)
  if (key === "ArrowRight") return clampSplitFraction(fraction + 0.05, width)
  if (key === "Home") return clampSplitFraction(0, width)
  if (key === "End") return clampSplitFraction(1, width)
  return fraction
}

type ResizableSplitProps = {
  left: ReactNode
  right: ReactNode
  fraction: number
  onFractionChange: (fraction: number) => void
  ariaLabel: string
  className?: string
}

export function ResizableSplit({
  left,
  right,
  fraction,
  onFractionChange,
  ariaLabel,
  className,
}: ResizableSplitProps) {
  const gridRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<{ left: number; width: number; fraction: number } | null>(null)
  const [width, setWidth] = useState(0)
  const clamped = clampSplitFraction(fraction, width)

  useEffect(() => {
    const grid = gridRef.current
    if (!grid || typeof ResizeObserver === "undefined") return
    setWidth(grid.getBoundingClientRect().width)
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(grid)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    gridRef.current?.style.setProperty("--split-fraction", String(clamped))
  }, [clamped])

  const commit = (next: number) => {
    const currentWidth = gridRef.current?.clientWidth ?? width
    onFractionChange(clampSplitFraction(next, currentWidth))
  }

  return (
    <div
      ref={gridRef}
      className={className ? `cert-split-grid ${className}` : "cert-split-grid"}
      style={{ "--split-fraction": clamped } as CSSProperties}
    >
      {left}
      <div
        role="separator"
        aria-label={ariaLabel}
        aria-orientation="vertical"
        aria-valuemin={Math.round((MIN_PREVIEW_WIDTH / Math.max(1, width - DIVIDER_WIDTH)) * 100)}
        aria-valuemax={Math.round((1 - MIN_INFO_WIDTH / Math.max(1, width - DIVIDER_WIDTH)) * 100)}
        aria-valuenow={Math.round(clamped * 100)}
        tabIndex={0}
        className="cert-split-divider"
        title="Drag to resize · double-click to reset"
        onDoubleClick={() => commit(DEFAULT_SPLIT_FRACTION)}
        onKeyDown={(event: KeyboardEvent<HTMLDivElement>) => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return
          event.preventDefault()
          commit(keyboardStep(event.key, clamped, width))
        }}
        onPointerDown={(event: PointerEvent<HTMLDivElement>) => {
          const grid = gridRef.current
          if (!grid) return
          event.preventDefault()
          const bounds = grid.getBoundingClientRect()
          dragRef.current = { left: bounds.left, width: bounds.width, fraction: clamped }
          event.currentTarget.setPointerCapture(event.pointerId)
        }}
        onPointerMove={(event: PointerEvent<HTMLDivElement>) => {
          const drag = dragRef.current
          if (!drag) return
          const next = clampSplitFraction(
            (event.clientX - drag.left) / (drag.width - DIVIDER_WIDTH),
            drag.width,
          )
          drag.fraction = next
          gridRef.current?.style.setProperty("--split-fraction", String(next))
        }}
        onPointerUp={(event: PointerEvent<HTMLDivElement>) => {
          const drag = dragRef.current
          if (!drag) return
          dragRef.current = null
          event.currentTarget.releasePointerCapture(event.pointerId)
          commit(drag.fraction)
        }}
        onPointerCancel={() => {
          const drag = dragRef.current
          if (!drag) return
          dragRef.current = null
          gridRef.current?.style.setProperty("--split-fraction", String(clamped))
        }}
      >
        <span className="cert-split-grip" aria-hidden="true" />
      </div>
      {right}
    </div>
  )
}
