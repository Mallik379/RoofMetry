/** "December 28, 2026" */
export const formatDay = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' })

/** A day without a time, such as "2026-12-12": "Dec 12, 2026" in every time zone. */
export const formatDate = (day: string) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString('en-US', {
    year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC',
  })

/** "Today, 10:42", "Yesterday", "Dec 23" or "Dec 23, 2024", in the person's own time zone. */
export function formatChange(iso: string, now = new Date()): string {
  const then = new Date(iso)
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  // Rounded, because a day with a clock change has 23 or 25 hours.
  const daysAgo = Math.round((day(now) - day(then)) / 86_400_000)
  if (daysAgo === 0) {
    const time = then.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
    return `Today, ${time}`
  }
  if (daysAgo === 1) return 'Yesterday'
  return then.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: then.getFullYear() === now.getFullYear() ? undefined : 'numeric',
  })
}
