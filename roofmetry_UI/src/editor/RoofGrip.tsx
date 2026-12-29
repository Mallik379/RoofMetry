import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import { toImage, type Point } from '../viewer/view.ts'
import { useEditor } from './context.ts'
import { pointsOf } from './outline.ts'
import type { Outline } from './types.ts'
import { moveRoof } from './whole.ts'

/** Lies over the drawn roof and moves all of it: by dragging, or with the arrow keys. */
export function RoofGrip() {
  const { store, state, viewer } = useEditor()
  const { outline } = state
  const drag = useRef<{ from: Point; corners: Outline['corners'] } | null>(null)
  const at = (event: PointerEvent) => toImage(viewer.view, viewer.at(event))

  function end() {
    drag.current = null
    store.endMerge()
  }
  function keyDown(event: KeyboardEvent) {
    const [dx, dy] =
      { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key] ?? []
    if (event.ctrlKey || event.metaKey || dx === undefined || dy === undefined) return
    event.preventDefault()
    const far = event.shiftKey ? 10 : 1
    store.change((o) => moveRoof(o, o.corners, dx * far, dy * far, viewer.image), 'roof keys')
  }
  return (
    <g
      className="handle roof-grip"
      tabIndex={0}
      role="button"
      aria-label="The whole roof. Drag it, or move it with the arrow keys."
      onPointerDown={(event) => {
        if (event.button !== 0) return
        event.currentTarget.setPointerCapture(event.pointerId)
        drag.current = { from: at(event), corners: outline.corners }
      }}
      onPointerMove={(event) => {
        if (!drag.current) return
        const { from, corners } = drag.current
        const p = at(event)
        store.change((o) => moveRoof(o, corners, p.x - from.x, p.y - from.y, viewer.image), 'roof drag')
      }}
      onPointerUp={end}
      onPointerCancel={end}
      onKeyDown={keyDown}
    >
      {outline.sections.map((s) => (
        <polygon
          key={s.id}
          points={pointsOf(outline, s).map(viewer.toScreen).map((p) => `${p.x},${p.y}`).join(' ')}
        />
      ))}
    </g>
  )
}
