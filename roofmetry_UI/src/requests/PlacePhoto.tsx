import { useCallback } from 'react'
import { findBuildings } from '../api/address.ts'
import type { CustomerRequest } from '../api/requests.ts'
import { useLoad } from '../api/useLoad.ts'

/** How much of the photo is shown around the building, in its pixels. */
const [WIDTH, HEIGHT] = [560, 300]

/** A small aerial photo with the building the customer pointed at. */
export function PlacePhoto({ request: { lon, lat, outline } }: { request: CustomerRequest }) {
  const { data, loading } = useLoad(
    useCallback(
      async () =>
        lon === null || lat === null
          ? null
          : findBuildings({ label: '', match: 'exact', attribution: '', lon, lat }),
      [lon, lat],
    ),
  )
  const photo = data?.photo
  // The address, the file and the link to the map are there without it.
  if (!photo) return <p className="soft">{loading ? 'Loading the photo…' : 'There is no photo of this place right now.'}</p>
  const xs = outline.map((p) => p.x)
  const ys = outline.map((p) => p.y)
  const middle = outline.length > 0
    ? { x: (Math.min(...xs) + Math.max(...xs)) / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2 }
    : { x: photo.width_px / 2, y: photo.height_px / 2 }
  const ring = outline.map((p) => `${p.x},${p.y}`).join(' ')
  return (
    <figure className="place-photo">
      <svg
        viewBox={`${middle.x - WIDTH / 2} ${middle.y - HEIGHT / 2} ${WIDTH} ${HEIGHT}`}
        role="img" aria-label={outline.length > 0 ? 'Aerial photo with the building the customer chose' : 'Aerial photo of the place'}
      >
        <image href={photo.url} width={photo.width_px} height={photo.height_px} />
        {outline.length > 0 ? (
          <>
            <polygon points={ring} fill="none" stroke="#1b1d1a" strokeWidth="9" />
            <polygon points={ring} fill="none" stroke="#ffe100" strokeWidth="5" />
          </>
        ) : (
          <circle cx={middle.x} cy={middle.y} r="18" fill="none" stroke="#ffe100" strokeWidth="5" />
        )}
      </svg>
      <figcaption className="soft">Photo: {photo.attribution}</figcaption>
    </figure>
  )
}
