import { useState } from 'react'
import { useEditor } from './context.ts'
import type { Mods } from './marks.tsx'
import { dropCorner, findSnap, moveCorner, type Snap } from './outline.ts'
import type { Point } from '../viewer/view.ts'

export const SNAP_PX = 10

/** Dragging corners, or moving them with the arrow keys, in any step. */
export function useCornerDrag(onStart?: () => void) {
  const { image, store, state, viewer } = useEditor()
  const { outline } = state
  const [moving, setMoving] = useState<{ id: string; snap: Snap | null } | null>(null)
  const inside = (p: Point): Point => ({
    x: Math.min(Math.max(p.x, 0), image.width_px),
    y: Math.min(Math.max(p.y, 0), image.height_px),
  })

  const handle = (id: string) => ({
    viewer,
    at: outline.corners[id]!,
    name: `Corner ${id.slice(1)}`,
    onMove: (to: Point, mods: Mods, how: 'drag' | 'keys') => {
      const p = inside(to)
      if (how === 'keys') return store.change((o) => moveCorner(o, id, p), `keys ${id}`)
      const snap = mods.alt ? null : findSnap(outline, p, SNAP_PX / viewer.view.scale, id)
      setMoving({ id, snap })
      onStart?.()
      store.change((o) => moveCorner(o, id, snap?.at ?? p), `corner ${id}`)
    },
    onDrop: () => {
      if (moving?.snap) {
        const { snap } = moving
        store.change((o) => dropCorner(o, id, snap), `corner ${id}`)
      }
      store.endMerge()
      setMoving(null)
    },
  })
  return {
    moving,
    /** Where the dragged corner is, for the magnifier. */
    at: (moving && outline.corners[moving.id]) ?? null,
    inside,
    handle,
    ids: [...new Set(outline.sections.flatMap((s) => s.corners))],
  }
}
