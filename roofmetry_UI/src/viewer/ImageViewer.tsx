import {
  useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode,
} from 'react'
import { Icon } from '../components/Icon.tsx'
import { Magnifier } from './Magnifier.tsx'
import type { Viewer } from './useViewer.ts'
import { toImage, toScreen, type Point } from './view.ts'

/** What a tool gets told. Positions are image pixels. */
export interface ToolEvents {
  /** A click on the image that was not a drag, or Enter at the cross. */
  onClick?: (p: Point, mods: ClickMods) => void
  onDoubleClick?: (p: Point) => void
  /** The pointer or the cross moves over the image; null when it leaves. */
  onHover?: (p: Point | null, mods: ClickMods) => void
}

export interface ClickMods {
  shift: boolean
  alt: boolean
  keys: boolean
}

interface Props extends ToolEvents {
  viewer: Viewer
  url: string
  /** Without it there is no switch for brightening. */
  brightUrl?: string
  /** Lines, handles and labels, drawn in screen pixels so they keep their size. */
  children?: ReactNode
  /** Buttons that float over the image. */
  tools?: ReactNode
  cursor?: string
  /** The exact point to show in the magnifier, and the lines to show in it. */
  magnify?: Point | null
  magnifyLines?: [Point, Point][]
  /** Arrow keys move a cross on the image instead of the image itself. */
  crosshair?: boolean
}

const modsOf = (event: { shiftKey: boolean; altKey: boolean }, keys = false): ClickMods => ({
  shift: event.shiftKey,
  alt: event.altKey,
  keys,
})

/** Handles take their own clicks and drags. */
const onHandle = (event: Event) =>
  event.target instanceof Element && event.target.closest('.handle') !== null

const CROSS_STEP_PX = 2
const CROSS_ROOM_PX = 60
const DRAG_AFTER_PX = 4
const PAN_KEY_PX = 60

const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  target.closest('input, select, textarea, button, a, [role=switch], dialog') !== null

function Cross({ at }: { at: Point }) {
  const lines = `M${at.x - 18} ${at.y}h36M${at.x} ${at.y - 18}v36`
  return (
    <g className="cross">
      <path d={lines} />
      <path d={lines} />
    </g>
  )
}

export function ImageViewer(props: Props) {
  const { viewer, url, brightUrl, children, tools, cursor, crosshair, onClick, onDoubleClick, onHover } = props
  const { magnify, magnifyLines = [] } = props
  const { view, box, at, zoomBy, moveBy, step, fit } = viewer
  const [bright, setBright] = useState(false)
  const [brightState, setBrightState] = useState<'none' | 'loading' | 'ready' | 'failed'>('none')
  // Another picture needs its own brightened copy.
  const brightOf = useRef(brightUrl)
  useEffect(() => {
    if (brightOf.current === brightUrl) return
    brightOf.current = brightUrl
    setBrightState(bright ? 'loading' : 'none')
  }, [brightUrl, bright])
  const [space, setSpace] = useState(false)
  const [panning, setPanning] = useState(false)
  const [lastClick, setLastClick] = useState('')
  const [cross, setCross] = useState<Point | null>(null)
  const pointers = useRef(new Map<number, Point>())
  const press = useRef<{ start: Point; dragged: boolean; panOnly: boolean } | null>(null)

  // React listens to the wheel passively, but the page must not scroll or zoom here.
  useEffect(() => {
    const element = box.current!
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const pixels = event.deltaMode === 1 ? event.deltaY * 33 : event.deltaY
      // Browsers report a pinch on a touchpad as a wheel with Ctrl and small steps.
      zoomBy(at(event), Math.exp(-pixels * (event.ctrlKey ? 0.01 : 0.0018)))
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [box, at, zoomBy])

  useEffect(() => {
    const down = (event: globalThis.KeyboardEvent) => {
      if (event.code !== 'Space' || isTyping(event.target)) return
      event.preventDefault()
      setSpace(true)
    }
    const up = (event: globalThis.KeyboardEvent) => event.code === 'Space' && setSpace(false)
    const away = () => setSpace(false)
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', away)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', away)
    }
  }, [])

  useEffect(() => setCross(null), [crosshair])

  function pointerDown(event: PointerEvent) {
    if (event.button > 1 || onHandle(event)) return
    setCross(null)
    const p = at(event)
    box.current!.setPointerCapture(event.pointerId)
    pointers.current.set(event.pointerId, p)
    // A second finger turns the press into a pinch, never into a click.
    const second = pointers.current.size > 1
    press.current = { start: p, dragged: second, panOnly: space || event.button === 1 }
  }

  function pointerMove(event: PointerEvent) {
    const p = at(event)
    const before = pointers.current.get(event.pointerId)
    if (!before || !press.current) {
      // With a button down a handle is being dragged; it reports that itself.
      if (event.buttons === 0) onHover?.(toImage(view, p), modsOf(event))
      return
    }
    const other = [...pointers.current].find(([id]) => id !== event.pointerId)?.[1]
    if (other) {
      const apart = (q: Point) => Math.hypot(q.x - other.x, q.y - other.y)
      const middle = { x: (p.x + other.x) / 2, y: (p.y + other.y) / 2 }
      if (apart(before) > 0) zoomBy(middle, apart(p) / apart(before))
      moveBy((p.x - before.x) / 2, (p.y - before.y) / 2)
    } else {
      const { start, dragged } = press.current
      if (!dragged && Math.hypot(p.x - start.x, p.y - start.y) < DRAG_AFTER_PX) return
      if (!dragged) {
        press.current.dragged = true
        setPanning(true)
        onHover?.(null, modsOf(event))
        moveBy(p.x - start.x, p.y - start.y)
      } else moveBy(p.x - before.x, p.y - before.y)
    }
    pointers.current.set(event.pointerId, p)
  }

  function pointerEnd(event: PointerEvent) {
    if (!pointers.current.delete(event.pointerId) || pointers.current.size > 0) return
    const pressed = press.current
    press.current = null
    setPanning(false)
    if (event.type !== 'pointerup' || !pressed || pressed.dragged || pressed.panOnly) return
    const p = toImage(view, pressed.start)
    setLastClick(`${Math.floor(p.x)},${Math.floor(p.y)}`)
    onClick?.(p, modsOf(event))
  }

  // The lines over the image are React portals of the open step. React would pass clicks on
  // them to that step instead of the viewer, so the viewer listens to the browser itself.
  const latest = useRef({ pointerDown, pointerMove, pointerEnd, leave, doubleClick })
  useLayoutEffect(() => {
    latest.current = { pointerDown, pointerMove, pointerEnd, leave, doubleClick }
  })
  function leave(event: PointerEvent) {
    onHover?.(null, modsOf(event))
  }
  function doubleClick(event: MouseEvent) {
    if (!space && !onHandle(event)) onDoubleClick?.(toImage(view, at(event)))
  }
  useEffect(() => {
    const element = box.current!
    const stop = new AbortController()
    const { signal } = stop
    // A click on a line would give the focus to the layer of lines; the keys belong here.
    const keepFocus = (event: MouseEvent) => {
      if (onHandle(event)) return
      event.preventDefault()
      element.focus({ preventScroll: true })
    }
    element.addEventListener('mousedown', keepFocus, { signal })
    element.addEventListener('pointerdown', (e) => latest.current.pointerDown(e), { signal })
    element.addEventListener('pointermove', (e) => latest.current.pointerMove(e), { signal })
    element.addEventListener('pointerup', (e) => latest.current.pointerEnd(e), { signal })
    element.addEventListener('pointercancel', (e) => latest.current.pointerEnd(e), { signal })
    element.addEventListener('pointerleave', (e) => latest.current.leave(e), { signal })
    element.addEventListener('dblclick', (e) => latest.current.doubleClick(e), { signal })
    return () => stop.abort()
  }, [box])

  function keyDown(event: KeyboardEvent) {
    if (event.defaultPrevented || event.target !== event.currentTarget) return
    if (event.ctrlKey || event.metaKey || event.altKey) return
    const move = {
      ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1],
    }[event.key]
    if (move && crosshair && viewer.screen) {
      const { width, height } = viewer.screen
      const far = Math.max(1, CROSS_STEP_PX / view.scale) * (event.shiftKey ? 10 : 1)
      const from = cross ?? toImage(view, { x: width / 2, y: height / 2 })
      // The first key press shows the cross, the next ones move it.
      const to = cross ? { x: from.x - move[0]! * far, y: from.y - move[1]! * far } : from
      setCross(to)
      const seen = toScreen(view, to)
      const push = (at: number, room: number) =>
        Math.max(CROSS_ROOM_PX - at, 0) + Math.min(room - CROSS_ROOM_PX - at, 0)
      if (push(seen.x, width) || push(seen.y, height)) moveBy(push(seen.x, width), push(seen.y, height))
      onHover?.(to, { shift: false, alt: event.altKey, keys: true })
    } else if (event.key === 'Enter' && crosshair && cross) {
      onClick?.(cross, { shift: false, alt: false, keys: true })
    } else if (move) moveBy(move[0]! * PAN_KEY_PX, move[1]! * PAN_KEY_PX)
    else if (event.key === '+' || event.key === '=') step(1)
    else if (event.key === '-') step(-1)
    else if (event.key === '0') fit()
    else return
    event.preventDefault()
  }

  const place = {
    width: viewer.image.width,
    height: viewer.image.height,
    transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})`,
    // Up close every pixel is shown as it is, not smoothed into its neighbours.
    imageRendering: view.scale >= 3 ? ('pixelated' as const) : undefined,
    visibility: viewer.screen ? undefined : ('hidden' as const),
  }
  return (
    <div className="viewer">
      <div
        ref={box}
        className="viewer-image"
        role="application"
        aria-label="The image. Arrow keys move it, plus and minus zoom, 0 shows all of it."
        tabIndex={0}
        data-last-click={lastClick}
        data-scale={view.scale}
        style={{ cursor: panning ? 'grabbing' : space ? 'grab' : (cursor ?? 'grab') }}
        onKeyDown={keyDown}
      >
        <img src={url} alt="" draggable={false} style={place} />
        {brightUrl && brightState !== 'none' && brightState !== 'failed' && (
          <img
            key={brightUrl}
            src={brightUrl}
            alt=""
            draggable={false}
            style={{ ...place, opacity: bright && brightState === 'ready' ? 1 : 0 }}
            onLoad={() => setBrightState('ready')}
            onError={() => {
              setBrightState('failed')
              setBright(false)
            }}
          />
        )}
        {viewer.screen && (
          <svg className="viewer-lines" width={viewer.screen.width} height={viewer.screen.height}>
            {children}
            {cross && <Cross at={toScreen(view, cross)} />}
          </svg>
        )}
        {magnify && !panning && (
          <Magnifier
            viewer={viewer}
            at={magnify}
            url={bright && brightUrl && brightState === 'ready' ? brightUrl : url}
            lines={magnifyLines}
          />
        )}
      </div>
      {brightUrl && <div className="floating brighten">
        <button
          type="button"
          role="switch"
          aria-checked={bright}
          onClick={() => {
            if (!bright && brightState !== 'ready') setBrightState('loading')
            setBright(!bright)
          }}
        >
          <Icon name="sun" />
          <span>
            Brighten shadows
            <small role="status">
              {brightState === 'failed'
                ? 'This did not work. Try again.'
                : bright && brightState === 'loading'
                  ? 'Brightening…'
                  : 'For viewing only'}
            </small>
          </span>
          <span className="switch" />
        </button>
      </div>}
      <div className="floating zoom" role="group" aria-label="Zoom">
        <button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => step(-1)}>
          <Icon name="minus" />
        </button>
        <output aria-label="Zoom level">{Math.round(view.scale * 100)}%</output>
        <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => step(1)}>
          <Icon name="plus" />
        </button>
        <button type="button" aria-label="Fit to screen" title="Fit to screen" onClick={fit}>
          <Icon name="fit" />
        </button>
      </div>
      {tools}
    </div>
  )
}
