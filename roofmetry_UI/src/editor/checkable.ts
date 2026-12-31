/** Numbers measured on site, beside those of the drawing. Plain functions, no React. */
import type { Check, NewCheck } from '../api/checks.ts'
import { formatArea, formatLength, type Units } from '../units.ts'
import { readLength } from './lengths.ts'
import { edgesOf } from './outline.ts'
import { nameOfEdge, readPitch, TYPE_NAMES } from './slopes.ts'
import { EDGE_TYPES, type Outline, type Result } from './types.ts'

export type Kind = 'length' | 'area' | 'pitch'

/** One number of the drawing that can be checked. */
export interface Checkable {
  key: string
  name: string
  kind: Kind
  group: string
  value: number | null
}

export function checkable(outline: Outline, result: Result): Checkable[] {
  const edges = new Map(edgesOf(outline).map((e) => [e.key, e]))
  const list: Checkable[] = [
    { key: 'total_area', name: 'Roof area', kind: 'area', group: 'Totals', value: result.totals.area_m2 },
  ]
  for (const type of EDGE_TYPES) {
    const total = result.totals.lengths[type]
    if (total && total.count > 0) {
      const name = `${TYPE_NAMES[type]}, all together`
      list.push({ key: `total:${type}`, name, kind: 'length', group: 'Totals', value: total.length_m })
    }
  }
  for (const e of result.edges) {
    const edge = edges.get(e.key)
    if (!edge) continue
    const name = nameOfEdge(outline, edge, e.type)
    list.push({ key: `edge:${e.key}`, name, kind: 'length', group: 'Borders', value: e.length_m })
  }
  for (const s of result.sections) {
    const name = `section ${s.label}`
    list.push({ key: `pitch:${s.id}`, name: `Pitch of ${name}`, kind: 'pitch', group: 'Sections', value: s.pitch12 })
    list.push({ key: `area:${s.id}`, name: `Area of ${name}`, kind: 'area', group: 'Sections', value: s.area_m2 })
  }
  // Two short borders on the same side would have the same name.
  const seen = new Map<string, number>()
  const count = (name: string) => list.filter((c) => c.name === name).length
  return list.map((c) => {
    if (count(c.name) === 1) return c
    const n = (seen.get(c.name) ?? 0) + 1
    seen.set(c.name, n)
    return { ...c, name: `${c.name} (${n})` }
  })
}

export const UNITS_OF: Record<Kind, { value: string; label: string }[]> = {
  length: [{ value: 'ft', label: 'feet and inches' }, { value: 'm', label: 'metres' }],
  area: [
    { value: 'sqft', label: 'sq ft' }, { value: 'squares', label: 'squares' }, { value: 'm2', label: 'm²' },
  ],
  pitch: [{ value: 'pitch12', label: 'rise per 12' }],
}

/** The unit a person most likely measured in. */
export const usualUnit = (kind: Kind, units: Units) =>
  kind === 'pitch' ? 'pitch12' : kind === 'length' ? units : units === 'ft' ? 'sqft' : 'm2'

export type ReadValue =
  | { ok: true; value: number; unit: NewCheck['unit'] }
  | { ok: false; message: string }

/** Reads the typed value. A wrong one says what is expected. */
export function readValue(text: string, kind: Kind, unit: string): ReadValue {
  if (kind === 'length') {
    const read = readLength(text, unit as Units)
    return read.ok ? { ok: true, value: read.m, unit: 'm' } : read
  }
  if (kind === 'pitch') {
    const read = readPitch(text)
    if (!read.ok) return read
    return read.pitch12 === null
      ? { ok: false, message: 'Type the rise per 12, such as 6 or 6.5.' }
      : { ok: true, value: read.pitch12, unit: 'pitch12' }
  }
  const typed = text.trim()
  const value = /^(\d+|\d{1,3}(,\d{3})+)(\.\d+)?$/.test(typed) ? Number(typed.replaceAll(',', '')) : 0
  return value > 0
    ? { ok: true, value, unit: unit as NewCheck['unit'] }
    : { ok: false, message: 'Type a number such as 1,250 or 1250.5.' }
}

export function writeValue(value: number, kind: Kind, units: Units): string {
  if (kind === 'pitch') return `${Number(value.toFixed(1))}/12`
  return kind === 'length' ? formatLength(value, units) : formatArea(value, units)
}

/** A difference in length without a sign: "1 ft 2 in", "7 in" or "0.36 m". Empty when it is
 * too small to show. */
export function writeGap(m: number, units: Units): string {
  if (units === 'm') return Math.abs(m) < 0.005 ? '' : formatLength(Math.abs(m), 'm')
  const inches = Math.round(Math.abs(m) / 0.0254)
  const [feet, rest] = [Math.floor(inches / 12), inches % 12]
  return [feet && `${feet} ft`, rest && `${rest} in`].filter(Boolean).join(' ')
}

/** "Same", or how far the site value is from the drawing. */
export function writeDifferenceOf(site: number, drawn: number, kind: Kind, units: Units): string {
  const gap = site - drawn
  const sign = gap > 0 ? '+' : '−'
  if (kind === 'length') {
    const words = writeGap(gap, units)
    return words ? `${sign}${words}` : 'Same'
  }
  const words = writeValue(Math.abs(gap), kind, units)
  return words === writeValue(0, kind, units) ? 'Same' : `${sign}${words}`
}

export const kindOf = (check: Check): Kind | null =>
  ({ m: 'length', m2: 'area', pitch12: 'pitch', count: null } as const)[check.unit]
