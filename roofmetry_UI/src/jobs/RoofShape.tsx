import { Icon } from '../components/Icon.tsx'

const [WIDTH, HEIGHT, ROOM] = [72, 54, 7]

/** A small picture of the drawn roof; a photo sign while there is no drawing. */
export function RoofShape({ shape }: { shape: [number, number][][] }) {
  const points = shape.flat()
  if (points.length === 0) return <Icon name="photo" size={28} />
  const [xs, ys] = [points.map((p) => p[0]), points.map((p) => p[1])]
  const [left, top] = [Math.min(...xs), Math.min(...ys)]
  const [width, height] = [Math.max(...xs) - left || 1, Math.max(...ys) - top || 1]
  const scale = Math.min((WIDTH - 2 * ROOM) / width, (HEIGHT - 2 * ROOM) / height)
  const [dx, dy] = [(WIDTH - width * scale) / 2, (HEIGHT - height * scale) / 2]
  return (
    <svg width={WIDTH} height={HEIGHT} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" aria-hidden="true">
      {shape.map((section, i) => (
        <polygon key={i} points={section.map(([x, y]) => `${(x - left) * scale + dx},${(y - top) * scale + dy}`).join(' ')} />
      ))}
    </svg>
  )
}
