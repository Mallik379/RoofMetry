/** Colour and material settings of a company. Plain functions, no React. */
import type { Materials } from '../api/company.ts'

/** Reads #1f4e79 or 1f4e79; null when it is not a colour. */
export function readColour(text: string): string | null {
  const digits = /^#?([0-9a-f]{6})$/i.exec(text.trim())?.[1]
  return digits ? `#${digits.toLowerCase()}` : null
}

const channels = (colour: string) =>
  [1, 3, 5].map((i) => Number.parseInt(colour.slice(i, i + 2), 16) / 255) as [number, number, number]

/** Contrast with white, from 1 (white itself) to 21 (black), as WCAG defines it. */
export function contrastWithWhite(colour: string): number {
  const [r, g, b] = channels(colour).map((c) =>
    c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4,
  ) as [number, number, number]
  return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05)
}

/** White text on this colour is hard to read. */
export const isTooLight = (colour: string) => contrastWithWhite(colour) < 4.5

/** The letters the PDF puts on this colour: the same rule as in app/reports/roof.py. */
export function lettersOn(colour: string): '#000000' | '#ffffff' {
  const [r, g, b] = channels(colour)
  return 0.299 * r + 0.587 * g + 0.114 * b > 0.6 ? '#000000' : '#ffffff'
}

export const MATERIALS: { key: keyof Materials; label: string; unit: string; most: number }[] = [
  { key: 'bundles_per_square', label: 'Shingles per square', unit: 'bundles', most: 20 },
  { key: 'underlayment_sqft_per_roll', label: 'Underlayment per roll', unit: 'sq ft', most: 20_000 },
  { key: 'cap_ft_per_bundle', label: 'Hip and ridge cap per bundle', unit: 'ft', most: 1000 },
  { key: 'starter_ft_per_bundle', label: 'Starter strip per bundle', unit: 'ft', most: 1000 },
  { key: 'ice_water_ft_per_roll', label: 'Ice and water barrier per roll', unit: 'ft', most: 1000 },
  { key: 'drip_edge_ft_per_piece', label: 'Drip edge per piece', unit: 'ft', most: 100 },
]

/** Reads 3, 66.7 or 1,000. Null when it is no number above 0 and up to `most`. */
export function readAmount(text: string, most: number): number | null {
  const typed = text.trim()
  if (!/^(\d+|\d{1,3}(,\d{3})+)(\.\d+)?$/.test(typed)) return null
  const value = Number(typed.replaceAll(',', ''))
  return value > 0 && value <= most ? value : null
}
