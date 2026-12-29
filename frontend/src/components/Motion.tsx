import { useEffect, useRef, useState } from "react"
import type { PointerEvent, ReactNode } from "react"

// Interaction patterns from the Kulhar design video. Each one respects
// prefers-reduced-motion: the CSS in index.css turns off the animation,
// and the scripted parts skip their pointer or timer logic.

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
}

function magnetOffset(event: PointerEvent<HTMLElement>, element: HTMLElement, strength: number) {
  const rect = element.getBoundingClientRect()
  return {
    x: (event.clientX - rect.left - rect.width / 2) * strength,
    y: (event.clientY - rect.top - rect.height / 2) * strength
  }
}

// 6. Magnetic Button: the control leans slightly toward the pointer.
export function MagneticLink({ href, children, className = "" }: { href: string; children: ReactNode; className?: string }) {
  const ref = useRef<HTMLAnchorElement>(null)
  function move(event: PointerEvent<HTMLAnchorElement>) {
    const element = ref.current
    if (!element || prefersReducedMotion()) return
    const { x, y } = magnetOffset(event, element, 0.22)
    element.style.transform = `translate(${x}px, ${y}px)`
  }
  function reset() {
    if (ref.current) ref.current.style.transform = ""
  }
  return <a ref={ref} href={href} className={`button primary magnetic ${className}`.trim()} onPointerMove={move} onPointerLeave={reset}>{children}</a>
}

// 1. Search Expand: the field widens on focus. Styled by `.search-expand` in index.css.

// 2. Skeleton Handoff: placeholder cards shimmer while a list loads.
export function SkeletonCards({ count = 3 }: { count?: number }) {
  return (
    <div className="profile-list" aria-busy="true" aria-label="Loading">
      {Array.from({ length: count }, (_, index) => (
        <article className="profile-card skeleton-card" key={index}>
          <div className="skeleton skeleton-avatar" />
          <div className="skeleton-lines">
            <span className="skeleton skeleton-line wide" />
            <span className="skeleton skeleton-line" />
          </div>
        </article>
      ))}
    </div>
  )
}

// 3. Tab Pill Glide: one pill slides between tabs.
export function TabPills<T extends string>({ options, value, onChange, label }: { options: { value: T; label: string }[]; value: T; onChange: (next: T) => void; label: string }) {
  const listRef = useRef<HTMLDivElement>(null)
  const [box, setBox] = useState({ left: 0, width: 0 })

  useEffect(() => {
    function measure() {
      const active = listRef.current?.querySelector<HTMLButtonElement>('[aria-selected="true"]')
      if (active) setBox({ left: active.offsetLeft, width: active.offsetWidth })
    }
    measure()
    window.addEventListener("resize", measure)
    return () => window.removeEventListener("resize", measure)
  }, [value, options.length])

  return (
    <div ref={listRef} className="tab-pills" role="tablist" aria-label={label}>
      <span className="tab-pill-indicator" aria-hidden="true" style={{ transform: `translateX(${box.left}px)`, width: box.width }} />
      {options.map(option => (
        <button key={option.value} type="button" role="tab" aria-selected={option.value === value} className="tab-pill" onClick={() => onChange(option.value)}>
          {option.label}
        </button>
      ))}
    </div>
  )
}

// 4. Toggle Squash: the knob stretches as it moves, then settles.
export function ToggleSwitch({ checked, onChange, label }: { checked: boolean; onChange: (next: boolean) => void; label: string }) {
  const [squash, setSquash] = useState(false)
  useEffect(() => {
    if (!squash) return
    const timer = window.setTimeout(() => setSquash(false), 450)
    return () => window.clearTimeout(timer)
  }, [squash])
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} className={`toggle-switch${checked ? " is-on" : ""}${squash ? " is-squash" : ""}`} onClick={() => { setSquash(true); onChange(!checked) }}>
      <span className="toggle-knob" />
    </button>
  )
}

// 5. Origin-Aware Menu: the dropdown grows out from the control that opened it.
export function OriginMenu({ label, options, onSelect }: { label: string; options: string[]; onSelect: (value: string) => void }) {
  function choose(value: string, element: HTMLElement) {
    onSelect(value)
    const details = element.closest("details")
    if (details) details.open = false
  }
  return (
    <details className="origin-menu">
      <summary className="button secondary">{label}</summary>
      <div className="origin-menu-panel" role="menu">
        {options.map(option => (
          <button key={option} type="button" role="menuitem" onClick={event => choose(option, event.currentTarget)}>{option}</button>
        ))}
      </div>
    </details>
  )
}

// 7. Button to Progress: fills while the action runs, then shows a done label.
export function ProgressButton({ idleLabel, doneLabel, onRun }: { idleLabel: string; doneLabel: string; onRun: () => Promise<void> | void }) {
  const [state, setState] = useState<"idle" | "running" | "done">("idle")
  async function run() {
    setState("running")
    const minimum = new Promise<void>(resolve => window.setTimeout(resolve, prefersReducedMotion() ? 0 : 1200))
    try {
      await Promise.all([Promise.resolve(onRun()), minimum])
      setState("done")
    } catch {
      setState("idle")
    }
  }
  return (
    <button type="button" className="progress-button" data-state={state} disabled={state !== "idle"} onClick={() => void run()}>
      <span className="progress-button-fill" aria-hidden="true" />
      <span className="progress-button-label">{state === "done" ? doneLabel : idleLabel}</span>
    </button>
  )
}

// 8. Velocity Tilt: the element swings further the faster it is dragged.
export function VelocityTilt({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  const drag = useRef<{ lastX: number; lastTime: number } | null>(null)
  function down(event: PointerEvent<HTMLDivElement>) {
    if (prefersReducedMotion()) return
    drag.current = { lastX: event.clientX, lastTime: performance.now() }
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function move(event: PointerEvent<HTMLDivElement>) {
    const current = drag.current
    if (!current || !ref.current) return
    const now = performance.now()
    const velocity = (event.clientX - current.lastX) / Math.max(1, now - current.lastTime)
    current.lastX = event.clientX
    current.lastTime = now
    const degrees = Math.max(-18, Math.min(18, velocity * 12))
    ref.current.style.transform = `rotate(${degrees}deg)`
  }
  function up() {
    drag.current = null
    if (ref.current) ref.current.style.transform = ""
  }
  return (
    <div ref={ref} className="velocity-tilt" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
      {children}
    </div>
  )
}

// 9. Hold to Confirm: holding fills a bar. Holding through calls onComplete;
// letting go early calls onRelease instead.
export function HoldToConfirm({ label, holdMs = 1500, onComplete, onRelease }: { label: string; holdMs?: number; onComplete: () => void; onRelease: () => void }) {
  const [progress, setProgress] = useState(0)
  const frame = useRef<number | null>(null)
  const startedAt = useRef(0)
  const completeRef = useRef(onComplete)
  completeRef.current = onComplete

  useEffect(() => () => {
    if (frame.current !== null) cancelAnimationFrame(frame.current)
  }, [])

  function tick(now: number) {
    const value = Math.min(1, (now - startedAt.current) / holdMs)
    if (value >= 1) {
      frame.current = null
      setProgress(0)
      completeRef.current()
      return
    }
    setProgress(value)
    frame.current = requestAnimationFrame(tick)
  }

  function start() {
    if (frame.current !== null) return
    if (prefersReducedMotion()) {
      completeRef.current()
      return
    }
    startedAt.current = performance.now()
    frame.current = requestAnimationFrame(tick)
  }

  function stop() {
    if (frame.current === null) return
    cancelAnimationFrame(frame.current)
    frame.current = null
    setProgress(0)
    onRelease()
  }

  return (
    <button
      type="button"
      className="hold-button"
      onPointerDown={start}
      onPointerUp={stop}
      onPointerLeave={stop}
      onPointerCancel={stop}
      onKeyDown={event => { if ((event.key === " " || event.key === "Enter") && !event.repeat) start() }}
      onKeyUp={event => { if (event.key === " " || event.key === "Enter") stop() }}
    >
      <span className="hold-button-fill" aria-hidden="true" style={{ transform: `scaleX(${progress})` }} />
      <span className="hold-button-label">{label}</span>
    </button>
  )
}

// 10. Liquid Heart: the like button fills like liquid, pops, then settles.
export function LikeButton({ liked, onToggle, label }: { liked: boolean; onToggle: () => void; label: string }) {
  const [popping, setPopping] = useState(false)
  useEffect(() => {
    if (!popping) return
    const timer = window.setTimeout(() => setPopping(false), 450)
    return () => window.clearTimeout(timer)
  }, [popping])
  return (
    <button type="button" aria-pressed={liked} className={`like-button${liked ? " is-liked" : ""}${popping ? " is-popping" : ""}`} onClick={() => { setPopping(true); onToggle() }}>
      <span className="like-fill" aria-hidden="true" />
      <svg className="like-icon" width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <path d="M12 21s-7-4.35-9.5-8.5C.8 9.6 2.2 5.5 6 5.5c2.2 0 3.5 1.3 4 2.2.5-.9 1.8-2.2 4-2.2 3.8 0 5.2 4.1 3.5 7C19 16.65 12 21 12 21z" />
      </svg>
      <span className="like-label">{label}</span>
    </button>
  )
}
