/** Everything is stored in metres. This is the only file that converts for display. */
export type Units = 'ft' | 'm'

export const M_PER_FT = 0.3048
const M2_PER_SQFT = M_PER_FT * M_PER_FT

export const toFeet = (m: number) => m / M_PER_FT
export const toSquareFeet = (m2: number) => m2 / M2_PER_SQFT
/** A roofing square is 100 square feet. */
export const toSquares = (m2: number) => toSquareFeet(m2) / 100

const number = (value: number, digits: number) =>
  // Adding 0 turns -0 into 0.
  (Number(value.toFixed(digits)) + 0).toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })

export function formatArea(m2: number, units: Units): string {
  return units === 'ft' ? `${number(toSquareFeet(m2), 0)} sq ft` : `${number(m2, 1)} m²`
}

export function formatLength(m: number, units: Units): string {
  return units === 'ft' ? `${number(toFeet(m), 1)} ft` : `${number(m, 2)} m`
}

/** For places nearby, where a whole foot or metre is enough. */
export const formatDistance = (m: number, units: Units) =>
  units === 'ft' ? `${number(toFeet(m), 0)} ft` : `${number(m, 0)} m`

export const formatSquares = (m2: number) => `${number(toSquares(m2), 1)} squares`
