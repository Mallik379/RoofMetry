import type { Viewer } from './useViewer.ts'
import { toScreen, type Point } from './view.ts'

const RADIUS = 90
const AWAY = 125

/** A round glass beside the pointer: the image at 4× or more around the exact point. */
export function Magnifier({ viewer, at, url, lines }: {
  viewer: Viewer
  at: Point
  url: string
  lines: [Point, Point][]
}) {
  const { view, screen, image } = viewer
  if (!screen) return null
  const scale = Math.min(Math.max(4, view.scale * 2), 32)
  const p = toScreen(view, at)
  // On the side with room, so that it never covers the point itself.
  const x = p.x + AWAY + RADIUS > screen.width ? p.x - AWAY : p.x + AWAY
  const y = p.y + AWAY + RADIUS > screen.height ? p.y - AWAY : p.y + AWAY
  const inGlass = (q: Point) => ({
    x: (q.x - at.x) * scale + RADIUS,
    y: (q.y - at.y) * scale + RADIUS,
  })
  const corner = inGlass({ x: 0, y: 0 })
  return (
    <div className="magnifier" style={{ left: x - RADIUS, top: y - RADIUS }} aria-hidden="true">
      <div className="glass">
        <img
          src={url}
          alt=""
          style={{
            width: image.width,
            height: image.height,
            transform: `translate(${corner.x}px, ${corner.y}px) scale(${scale})`,
          }}
        />
        <svg width={2 * RADIUS} height={2 * RADIUS}>
          {lines.map(([a, b], i) => {
            const [from, to] = [inGlass(a), inGlass(b)]
            return <line key={i} x1={from.x} y1={from.y} x2={to.x} y2={to.y} className="glass-line" />
          })}
          <path d={`M${RADIUS} 0V${2 * RADIUS}M0 ${RADIUS}H${2 * RADIUS}`} className="glass-cross" />
        </svg>
      </div>
      <span>{Math.round(scale)}× magnifier</span>
    </div>
  )
}
