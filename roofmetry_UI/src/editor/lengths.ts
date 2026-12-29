import { M_PER_FT, toFeet, type Units } from '../units.ts'

export type ReadLength = { ok: true; m: number } | { ok: false; message: string }

const EXAMPLE = {
  ft: 'Type feet such as 40 or 40.5, or feet and inches such as 40\' 6".',
  m: 'Type metres such as 12 or 12.35.',
}

const NUMBER = String.raw`\d+(?:\.\d+)?|\.\d+`
const FEET = new RegExp(`^(${NUMBER})(?:ft|feet|foot|')?$`)
const INCHES = String.raw`(?:(\d+(?:\.\d+)?)(?:(?:-|\s)(\d+)/(\d+))?|(\d+)/(\d+))`
const FEET_INCHES = new RegExp(
  String.raw`^(?:(\d+)\s*(?:ft|feet|foot|')\s*-?\s*)?${INCHES}\s*(in|inch|inches|")?$`,
)

/** Reads what a person typed as a length: 40, 40.5, 40' 6", 40'6 or, in metres, 12.35. */
export function readLength(text: string, units: Units): ReadLength {
  const wrong = { ok: false, message: EXAMPLE[units] } as const
  const typed = text
    .trim()
    .toLowerCase()
    .replace(/[’′‘`]/g, "'")
    .replace(/[”″“]|''/g, '"')
  const good = (m: number): ReadLength =>
    m > 0 && Number.isFinite(m)
      ? { ok: true, m }
      : { ok: false, message: 'The length must be more than 0.' }

  if (units === 'm') {
    // 12,35 is how much of the world writes 12.35; 1,200 could mean two things.
    const metres = /^(\d+(?:[.,]\d+)?|\.\d+)\s*(?:m|metres?|meters?)?$/.exec(typed)?.[1]
    if (!metres || /,\d{3}$/.test(metres)) return wrong
    return good(Number(metres.replace(',', '.')))
  }

  const feet = FEET.exec(typed.replace(/\s+(?=ft|feet|foot|')/, ''))?.[1]
  if (feet) return good(Number(feet) * M_PER_FT)

  const parts = FEET_INCHES.exec(typed)
  if (!parts) return wrong
  const [, whole, inch, over, under, onlyOver, onlyUnder, mark] = parts
  if (!whole && !mark) return wrong // "6 1/2" could be anything
  const fraction = (a?: string, b?: string) => (a && b ? Number(a) / Number(b) : 0)
  const inches = Number(inch ?? 0) + fraction(over, under) + fraction(onlyOver, onlyUnder)
  if (whole && inches >= 12) {
    return { ok: false, message: 'Inches after the feet go up to 11.' }
  }
  return good((Number(whole ?? 0) + inches / 12) * M_PER_FT)
}

/** A length as a person would type it: at most two decimals, no needless zeros. */
export function writeLength(m: number, units: Units): string {
  const value = units === 'ft' ? toFeet(m) : m
  return `${Number(value.toFixed(2))} ${units}`
}

/** "+0.4%", "−0.5%" or "0.0%", with a real minus sign. */
export function writeDifference(percent: number): string {
  const digits = Math.abs(percent).toFixed(1)
  if (Number(digits) === 0) return '0.0%'
  return `${percent > 0 ? '+' : '−'}${digits}%`
}
