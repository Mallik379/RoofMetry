export interface Day {
  day: string
  calls: number
}

const iso = (d: Date) => d.toISOString().slice(0, 10)

/** Every one of the last days, oldest first: the server leaves out those without a call. */
export function everyDay(rows: Day[], days = 30, today = new Date()): Day[] {
  const calls = new Map(rows.map((r) => [r.day, r.calls]))
  // The server counts by its own day, which can be one ahead of this one.
  const newest = rows.map((r) => r.day).reduce((a, b) => (a > b ? a : b), iso(today))
  const end = Date.parse(`${newest}T00:00:00Z`)
  return Array.from({ length: days }, (_, i) => {
    const day = iso(new Date(end - (days - 1 - i) * 86_400_000))
    return { day, calls: calls.get(day) ?? 0 }
  })
}
