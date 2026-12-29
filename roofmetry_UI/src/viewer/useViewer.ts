import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  centred, fitView, limited, nextScale, toImage, toScreen as onScreen, viewOf, zoomAt,
  type Point, type Size, type View,
} from './view.ts'

export interface Viewer {
  image: Size
  /** The viewer's own size on the screen; null until it is known. */
  screen: Size | null
  view: View
  box: React.RefObject<HTMLDivElement | null>
  /** Screen position inside the viewer, from a mouse or touch event. */
  at: (event: { clientX: number; clientY: number }) => Point
  /** Where an image point is inside the viewer. */
  toScreen: (p: Point) => Point
  zoomBy: (at: Point, factor: number) => void
  step: (direction: 1 | -1) => void
  moveBy: (dx: number, dy: number) => void
  fit: () => void
  show: (points: Point[]) => void
}

/** Holds the zoom and position of one image. */
export function useViewer(width: number, height: number): Viewer {
  const image = useMemo(() => ({ width, height }), [width, height])
  const box = useRef<HTMLDivElement>(null)
  const [state, setState] = useState<{ screen: Size | null; view: View; fitted: boolean }>({
    screen: null,
    view: { scale: 1, x: 0, y: 0 },
    fitted: true,
  })

  useLayoutEffect(() => {
    const element = box.current!
    const measure = () => {
      const screen = { width: element.clientWidth, height: element.clientHeight }
      if (screen.width === 0 || screen.height === 0) return
      setState((s) => {
        if (!s.screen || s.fitted) return { screen, view: fitView(image, screen), fitted: true }
        const old = s.screen
        const middle = toImage(s.view, { x: old.width / 2, y: old.height / 2 })
        const view = limited(centred(image, screen, s.view.scale, middle), image, screen)
        return { ...s, screen, view }
      })
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [image])

  const change = useCallback(
    (next: (view: View, screen: Size) => View) =>
      setState((s) => {
        if (!s.screen) return s
        const view = next(s.view, s.screen)
        return { screen: s.screen, view, fitted: view.scale === fitView(image, s.screen).scale }
      }),
    [image],
  )

  const at = useCallback((event: { clientX: number; clientY: number }) => {
    const rect = box.current!.getBoundingClientRect()
    return { x: event.clientX - rect.left, y: event.clientY - rect.top }
  }, [])
  const zoomBy = useCallback(
    (p: Point, factor: number) => change((v, s) => zoomAt(v, p, v.scale * factor, image, s)),
    [change, image],
  )
  const step = useCallback(
    (direction: 1 | -1) =>
      change((v, s) => {
        const middle = { x: s.width / 2, y: s.height / 2 }
        return zoomAt(v, middle, nextScale(v.scale, direction), image, s)
      }),
    [change, image],
  )
  const moveBy = useCallback(
    (dx: number, dy: number) =>
      change((v, s) => limited({ scale: v.scale, x: v.x + dx, y: v.y + dy }, image, s)),
    [change, image],
  )
  const fit = useCallback(() => change((_, s) => fitView(image, s)), [change, image])
  const show = useCallback(
    (points: Point[]) => change((_, s) => viewOf(points, image, s)),
    [change, image],
  )

  const { screen, view } = state
  const toScreen = useCallback((p: Point) => onScreen(view, p), [view])
  return useMemo(
    () => ({ image, screen, view, box, at, toScreen, zoomBy, step, moveBy, fit, show }),
    [image, screen, view, at, toScreen, zoomBy, step, moveBy, fit, show],
  )
}
