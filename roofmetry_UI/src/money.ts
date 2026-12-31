/** Amounts come in the smallest unit of their currency, such as cents. */
const digitsOf = (currency: string) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency }).resolvedOptions().maximumFractionDigits ?? 2

/** "$45", "$45.50" or "€1,200" */
export function formatMoney(minor: number, currency: string): string {
  const digits = digitsOf(currency)
  const whole = minor % 10 ** digits === 0
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency, minimumFractionDigits: whole ? 0 : digits, maximumFractionDigits: digits,
  }).format(minor / 10 ** digits)
}

/** Reads "45", "45.50" or "1,200". Null when it is no amount above zero. */
export function readMoney(text: string, currency: string): number | null {
  const digits = digitsOf(currency)
  const plain = text.trim().replace(/^[$€£₹]\s*/, '')
  const good = /^(\d+|\d{1,3}(,\d{3})+)(\.\d+)?$/.exec(plain)
  if (!good || (good[3]?.length ?? 1) - 1 > digits) return null
  const minor = Math.round(Number(plain.replaceAll(',', '')) * 10 ** digits)
  return minor > 0 && minor <= 100_000_000 ? minor : null
}

/** For a field: 4550 becomes "45.50". */
export const writeMoney = (minor: number, currency: string) => {
  const digits = digitsOf(currency)
  return minor % 10 ** digits === 0 ? String(minor / 10 ** digits) : (minor / 10 ** digits).toFixed(digits)
}
