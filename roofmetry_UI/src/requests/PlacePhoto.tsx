import { useCallback } from 'react'
import { findBuildings } from '../api/address.ts'
import type { CustomerRequest } from '../api/requests.ts'
import { useLoad } from '../api/useLoad.ts'
import { PhotoWithOutline } from '../components/PhotoWithOutline.tsx'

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
  return (
    <PhotoWithOutline
      url={photo.url} width={photo.width_px} height={photo.height_px} outline={outline} by={photo.attribution}
      label="Aerial photo with the building the customer chose"
    />
  )
}
