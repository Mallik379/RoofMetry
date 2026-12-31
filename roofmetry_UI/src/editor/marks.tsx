/** Things drawn over the image, in screen pixels. */
import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import type { Canvas } from './RoofLines.tsx'
import type { Viewer } from '../viewer/useViewer.ts'
import { toImage, toScreen, type Point } from '../viewer/view.ts'

const DRAG_AFTER_PX = 3

export interface Mods {
  shift: boolean
  alt: boolean
}

interface HandleProps {
  viewer: Viewer
  /** Image pixels. */
  at: Point
  name: string
  /** A corner is round, a downspout square. */
  kind?: 'corner' | 'spout' | 'drain'
  selected?: boolean
  /** Clicked, or reached with the Tab key. */
  onSelect?: () => void
  /** Clicked only. */
  onPress?: () => void
  /** Called for every movement of a drag, and for arrow keys. */
  onMove: (p: Point, mods: Mods, how: 'drag' | 'keys') => void
  onDrop?: () => void
  /** Only shown: clicks go through to the image. */
  passive?: boolean
}

/** A round handle that can be dragged, or moved with the arrow keys. */
export function Handle(props: HandleProps) {
  const { viewer, at, name, kind = 'corner', selected, onSelect, onPress, onMove, onDrop, passive } = props
  const drag = useRef<{ from: Point; grab: Point; moved: boolean } | null>(null)
  const p = toScreen(viewer.view, at)

  function move(event: PointerEvent) {
    if (!drag.current) return
    const now = viewer.at(event)
    const { from, grab } = drag.current
    if (!drag.current.moved && Math.hypot(now.x - from.x, now.y - from.y) < DRAG_AFTER_PX) return
    drag.current.moved = true
    const to = toImage(viewer.view, { x: now.x - grab.x, y: now.y - grab.y })
    onMove(to, { shift: event.shiftKey, alt: event.altKey }, 'drag')
  }

  function end(event: PointerEvent) {
    if (!drag.current) return
    const { moved } = drag.current
    drag.current = null
    if (moved) onDrop?.()
    else if (event.type === 'pointerup') {
      onSelect?.()
      onPress?.()
    }
  }

  function keyDown(event: KeyboardEvent) {
    const [dx, dy] =
      { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key] ?? []
    if (event.ctrlKey || event.metaKey || dx === undefined || dy === undefined) return
    event.preventDefault()
    const far = event.shiftKey ? 10 : 1
    onMove({ x: at.x + dx * far, y: at.y + dy * far }, { shift: false, alt: true }, 'keys')
  }

  return (
    <g
      className={`handle ${kind}${selected ? ' selected' : ''}`}
      tabIndex={passive ? -1 : 0}
      style={passive ? { pointerEvents: 'none' } : undefined}
      role="button"
      aria-label={name}
      transform={`translate(${p.x} ${p.y})`}
      onPointerDown={(event) => {
        if (event.button !== 0) return
        event.currentTarget.setPointerCapture(event.pointerId)
        const from = viewer.at(event)
        drag.current = { from, grab: { x: from.x - p.x, y: from.y - p.y }, moved: false }
      }}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onFocus={(event) => event.currentTarget.matches(':focus-visible') && onSelect?.()}
      onKeyDown={keyDown}
    >
      <circle r="12" className="handle-room" />
      {kind === 'spout' ? (
        <rect x="-8" y="-8" width="16" height="16" rx="3" className="handle-dot" />
      ) : (
        <circle r="7" className="handle-dot" />
      )}
    </g>
  )
}

/** A line between two image points, on a white base so it shows on any photo. */
export function Line({ viewer, a, b, className = '' }: {
  viewer: Canvas
  a: Point
  b: Point
  className?: string
}) {
  const from = viewer.toScreen(a)
  const to = viewer.toScreen(b)
  const place = { x1: from.x, y1: from.y, x2: to.x, y2: to.y }
  return (
    <g className={`line ${className}`}>
      <line {...place} className="line-base" />
      <line {...place} className="line-top" />
    </g>
  )
}

/** A small sign. `away` moves it from its place, in screen pixels. */
export function Label({ viewer, at, text, away = { x: 0, y: 0 }, className = '' }: {
  viewer: Canvas
  at: Point
  text: string
  away?: Point
  className?: string
}) {
  const p = viewer.toScreen(at)
  const width = text.length * 7.7 + 20
  return (
    <g className={`label ${className}`} transform={`translate(${p.x + away.x} ${p.y + away.y})`}>
      <rect x={-width / 2} y={-14} width={width} height={28} rx={4} />
      <text textAnchor="middle" dominantBaseline="central">
        {text}
      </text>
    </g>
  )
}

export const middle = (a: Point, b: Point): Point => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 })
