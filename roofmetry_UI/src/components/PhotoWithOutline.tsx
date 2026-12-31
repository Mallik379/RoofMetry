import type { Point } from '../viewer/view.ts'

/** How much of the photo is shown around the building, in its pixels. */
const [WIDTH, HEIGHT] = [560, 300]

/** A part of an aerial photo, with one building drawn on it. */
export function PhotoWithOutline({ url, width, height, outline, by, label }: {
  url: string
  width: number
  height: number
  outline: Point[]
  by: string
  label: string
}) {
  const xs = outline.map((p) => p.x)
  const ys = outline.map((p) => p.y)
  const middle = outline.length > 0
    ? { x: (Math.min(...xs) + Math.max(...xs)) / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2 }
    : { x: width / 2, y: height / 2 }
  const ring = outline.map((p) => `${p.x},${p.y}`).join(' ')
  return (
    <figure className="place-photo">
      <svg
        viewBox={`${middle.x - WIDTH / 2} ${middle.y - HEIGHT / 2} ${WIDTH} ${HEIGHT}`}
        role="img" aria-label={outline.length > 0 ? label : 'Aerial photo of the place'}
      >
        <image href={url} width={width} height={height} />
        {outline.length > 0 ? (
          <>
            <polygon points={ring} fill="none" stroke="#1b1d1a" strokeWidth="9" />
            <polygon points={ring} fill="none" stroke="#ffe100" strokeWidth="5" />
          </>
        ) : (
          <circle cx={middle.x} cy={middle.y} r="18" fill="none" stroke="#ffe100" strokeWidth="5" />
        )}
      </svg>
      <figcaption className="soft">Photo: {by}</figcaption>
    </figure>
  )
}
