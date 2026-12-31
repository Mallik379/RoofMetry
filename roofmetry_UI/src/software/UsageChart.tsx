import { useState } from 'react'
import { formatDate } from '../dates.ts'
import type { Day } from './usage.ts'

const [WIDTH, HEIGHT] = [420, 110]

/** Calls per day as bars, with the same numbers as a table. */
export function UsageChart({ days }: { days: Day[] }) {
  const [at, setAt] = useState<number | null>(null)
  const most = Math.max(1, ...days.map((d) => d.calls))
  const total = days.reduce((sum, d) => sum + d.calls, 0)
  const step = WIDTH / days.length
  const shown = at === null ? null : days[at]!
  const words = (d: Day) => `${formatDate(d.day)}: ${d.calls.toLocaleString('en-US')} ${d.calls === 1 ? 'call' : 'calls'}`
  return (
    <figure className="usage">
      <p className="soft" aria-hidden="true">{shown ? words(shown) : `Most on one day: ${most > 1 || total > 0 ? most.toLocaleString('en-US') : 0}`}</p>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT + 1}`} role="img"
        aria-label={`Calls per day for the last ${days.length} days, ${total.toLocaleString('en-US')} together`}
        onPointerLeave={() => setAt(null)}
      >
        {days.map((d, i) => {
          const tall = d.calls === 0 ? 0 : Math.max(3, (d.calls / most) * HEIGHT)
          const [x, wide, r] = [i * step + 1.5, step - 3, Math.min(4, tall)]
          return (
            <g key={d.day} onPointerEnter={() => setAt(i)} onPointerDown={() => setAt(i)}>
              <rect x={i * step} y="0" width={step} height={HEIGHT} fill="transparent" />
              {tall > 0 && (
                <path
                  className={at === null || at === i ? 'bar' : 'bar pale'}
                  d={`M${x} ${HEIGHT}v${r - tall}q0 ${-r} ${r} ${-r}h${wide - 2 * r}q${r} 0 ${r} ${r}v${tall - r}z`}
                />
              )}
            </g>
          )
        })}
        <line x1="0" x2={WIDTH} y1={HEIGHT + 0.5} y2={HEIGHT + 0.5} />
      </svg>
      <div className="ends soft" aria-hidden="true">
        <span>{formatDate(days[0]!.day)}</span><span>{formatDate(days.at(-1)!.day)}</span>
      </div>
      <details>
        <summary>Show as a table</summary>
        <table className="projects">
          <thead><tr><th scope="col">Day</th><th scope="col" className="right">Calls</th></tr></thead>
          <tbody>
            {days.filter((d) => d.calls > 0).reverse().map((d) => (
              <tr key={d.day}><td>{formatDate(d.day)}</td><td className="right">{d.calls.toLocaleString('en-US')}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}
