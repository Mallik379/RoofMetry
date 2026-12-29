import { expect, test } from 'vitest'
import { mapsUrl } from './MapsLink.tsx'

test('the Google Maps link has latitude first', () => {
  expect(mapsUrl(-84.5, 38.05)).toBe(
    'https://www.google.com/maps/@?api=1&map_action=map&center=38.05%2C-84.5&zoom=20&basemap=satellite',
  )
})
