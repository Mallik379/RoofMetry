/** An ordinary link for looking at the house. The app itself loads nothing from Google. */
export const mapsUrl = (lon: number, lat: number) =>
  `https://www.google.com/maps/@?api=1&map_action=map&center=${lat}%2C${lon}&zoom=20&basemap=satellite`

export function MapsLink({ lon, lat }: { lon: number; lat: number }) {
  return (
    <a href={mapsUrl(lon, lat)} target="_blank" rel="noopener noreferrer">
      Open in Google Maps
    </a>
  )
}
