/** The measured numbers, for the panel and for the print view. */
import { formatArea, formatLength, type Units } from '../units.ts'
import { TYPE_NAMES } from './slopes.ts'
import { EDGE_TYPES, type EdgeType, type Result } from './types.ts'

export function LineSample({ type }: { type: EdgeType }) {
  return (
    <svg width="36" height="10" className={`line line-sample type-${type}`} aria-hidden="true">
      <line x1="1" x2="35" y1="5" y2="5" className="line-top" />
    </svg>
  )
}

interface LengthsProps {
  result: Result
  units: Units
  /** Enters a value from the site for all edges of this type. */
  onCheck?: (type: EdgeType) => void
}

export function LengthsTable({ result, units, onCheck }: LengthsProps) {
  const rows = EDGE_TYPES.flatMap((type) => {
    const total = result.totals.lengths[type]
    return total && total.count > 0 ? [{ type, ...total }] : []
  })
  return (
    <table className="numbers">
      <thead>
        <tr>
          <th scope="col">Edge</th>
          <th scope="col">Total</th>
          <th scope="col">Estimated</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.type}>
            <th scope="row">
              <LineSample type={r.type} /> {TYPE_NAMES[r.type]}
              {onCheck && (
                <button
                  type="button"
                  className="link"
                  aria-label={`Checked on site: ${TYPE_NAMES[r.type].toLowerCase()}`}
                  onClick={() => onCheck(r.type)}
                >
                  Checked on site
                </button>
              )}
            </th>
            <td className="strong">{formatLength(r.length_m, units)}</td>
            <td className="soft">
              {r.estimated_m > 0 && <>{formatLength(r.estimated_m, units)}<span className="hidden"> of it estimated</span></>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export const estimatedCount = (result: Result) =>
  result.edges.filter((e) => e.review === 'estimated').length

/** "1 edge is estimated. …" or nothing. */
export function EstimatedNote({ result }: { result: Result }) {
  const count = estimatedCount(result)
  if (count === 0) return null
  return (
    <p className="advice">
      {count === 1 ? '1 edge is' : `${count} edges are`} estimated, because the photo does not show{' '}
      {count === 1 ? 'it' : 'them'} clearly. Measure {count === 1 ? 'it' : 'them'} on site before
      ordering material.
    </p>
  )
}

export function BigArea({ m2, units }: { m2: number; units: Units }) {
  const [number, ...unit] = formatArea(m2, units).split(' ')
  return (
    <p className="big-area">
      {number} <span>{unit.join(' ')}</span>
    </p>
  )
}
