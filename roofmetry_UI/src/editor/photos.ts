/** What the app knows about the photos of a roof, in words. Plain functions, no React. */
import type { ImageChoice } from '../api/projects.ts'

const REASONS: Record<string, string> = {
  incomplete: 'Part of the roof is missing on it',
  borders_in_shadow: 'Borders in deep shadow',
  borders_hidden: 'Part of the border shows no clear line',
  trees_over_roof: 'Trees over part of the roof',
  rough: 'A blurry national photo, for a rough estimate only',
  coarse: 'Shows few details',
  blurred: 'Blurred',
  old: 'An old photo',
  no_outline: 'The map has no outline here, so the borders could not be compared',
  not_aligned: 'The map outline could not be lined up with it',
}

export const reasonsOf = (photo: ImageChoice): string[] =>
  (photo.rating.reasons ?? []).flatMap((code) => REASONS[code] ?? [])

/** The coarse national photo, the last choice when there is no better one. */
export const isRough = (photo: ImageChoice): boolean =>
  photo.rating.reasons?.includes('rough') ?? false

/** No better photo of this place exists, so looking again is no use. */
export const isLastChoice = (photo: ImageChoice): boolean =>
  photo.rating.reasons?.includes('no_better_here') ?? false

/** "94% of the roof border is visible"; null when that could not be judged. */
export function visibleOf(photo: ImageChoice): string | null {
  const share = photo.rating.border_visible
  return share == null ? null : `${Math.round(share * 100)}% of the roof border is visible`
}

/** No other photo shows more of the border. */
export function isClearest(photo: ImageChoice, all: ImageChoice[]): boolean {
  const share = photo.rating.border_visible
  return share != null && all.every((p) => (p.rating.border_visible ?? 0) <= share)
}

/** "April 2025", or only the year when the flights took longer than a month. */
export function takenOf({ captured_from, captured_to }: ImageChoice): string {
  if (!captured_to) return 'Date not known'
  const year = captured_to.slice(0, 4)
  if (captured_from?.slice(0, 7) === captured_to.slice(0, 7)) {
    // At noon UTC the day, and so the month, is the same nearly everywhere.
    return new Date(`${captured_to.slice(0, 10)}T12:00:00Z`).toLocaleDateString('en-US', {
      month: 'long', year: 'numeric', timeZone: 'UTC',
    })
  }
  const first = captured_from?.slice(0, 4)
  return first && first !== year ? `${first} to ${year}` : year
}

/** "15 cm (6 in)" */
export function pixelSize(m: number): string {
  const [cm, inches] = [m * 100, m / 0.0254]
  const short = (n: number) => (n < 3 ? n.toFixed(1) : n.toFixed(0))
  return `${short(cm)} cm (${short(inches)} in)`
}
