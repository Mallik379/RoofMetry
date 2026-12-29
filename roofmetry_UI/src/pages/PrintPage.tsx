import { useCallback, useEffect } from 'react'
import { Link, useParams } from 'react-router'
import { listMeasurements } from '../api/measurements.ts'
import { getProject } from '../api/projects.ts'
import { useLoad } from '../api/useLoad.ts'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { formatDay } from '../dates.ts'
import { BigArea, estimatedCount, LengthsTable } from '../editor/Numbers.tsx'
import { edgesOf } from '../editor/outline.ts'
import { SectionLetter, SectionShape, TypedEdges } from '../editor/RoofLines.tsx'
import { readOutline, readResult, type Outline, type Result } from '../editor/types.ts'
import { formatArea, formatSquares, type Units } from '../units.ts'
import { toScreen, type Point } from '../viewer/view.ts'

const WIDTH = 736
const MAX_HEIGHT = 440
/** Room for the lengths around the roof. */
const ROOM = 90

function Diagram({ outline, result, units }: { outline: Outline; result: Result; units: Units }) {
  const used = outline.sections.flatMap((s) => s.corners.flatMap((id) => outline.corners[id] ?? []))
  const [xs, ys] = [used.map((p) => p.x), used.map((p) => p.y)]
  const [left, top] = [Math.min(...xs), Math.min(...ys)]
  const [width, height] = [Math.max(...xs) - left || 1, Math.max(...ys) - top || 1]
  const scale = Math.min((WIDTH - 2 * ROOM) / width, (MAX_HEIGHT - 2 * ROOM) / height)
  const tall = height * scale + 2 * ROOM
  const view = { scale, x: (WIDTH - width * scale) / 2 - left * scale, y: ROOM - top * scale }
  const viewer = { view, toScreen: (p: Point) => toScreen(view, p) }
  return (
    <svg className="diagram" viewBox={`0 0 ${WIDTH} ${tall}`} role="img" aria-label="Diagram of the roof">
      {outline.sections.map((s) => (
        <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} />
      ))}
      <TypedEdges viewer={viewer} outline={outline} edges={edgesOf(outline)} result={result} units={units} short />
      {outline.sections.map((s) => (
        <SectionLetter key={s.id} viewer={viewer} outline={outline} section={s} />
      ))}
    </svg>
  )
}

/** One sheet with the roof and its numbers, for the printer or a PDF. */
export function PrintPage() {
  const { id = '' } = useParams()
  const { data, error, reload } = useLoad(
    useCallback(
      async (signal: AbortSignal) => {
        const [project, versions] = await Promise.all([getProject(id, signal), listMeasurements(id, signal)])
        return { project, versions }
      },
      [id],
    ),
  )
  const name = data?.project.name
  useEffect(() => {
    if (!name) return
    // The browser offers the title as the name of the PDF file.
    const before = document.title
    document.title = `${name}, roof measurement`
    return () => void (document.title = before)
  }, [name])
  if (error) return <ProblemPage error={error} onRetry={reload} />
  if (!data) return <p className="loading">Loading…</p>

  const { project, versions } = data
  const outline = readOutline(project.outline)
  const result = readResult(project.result)
  const units = project.display_units
  const version = project.status === 'confirmed' ? versions[0] : undefined
  const area = (m2: number | null) => (m2 === null ? 'Not available yet' : formatArea(m2, units))
  return (
    <div className="print">
      <div className="print-bar">
        <Link to={`/projects/${id}?step=results`} className="button plain">
          Back to the project
        </Link>
        <button type="button" className="button dark" onClick={() => window.print()}>
          Print
        </button>
      </div>
      <article className="sheet">
        <header>
          <div>
            <h1>{project.name}</h1>
            <p>{project.address}</p>
          </div>
          <div>
            <p>{version ? `Roof measurement, version ${version.version}` : 'Draft, not confirmed'}</p>
            <p>{formatDay(version?.created_at ?? project.updated_at)}</p>
          </div>
        </header>
        {!result || outline.sections.length === 0 ? (
          <p>Nothing is drawn yet.</p>
        ) : (
          <>
            <Diagram outline={outline} result={result} units={units} />
            <dl className="figures">
              <div>
                <dt>Roof area</dt>
                <dd>
                  {result.totals.area_m2 === null ? 'Not available yet' : <BigArea m2={result.totals.area_m2} units={units} />}
                </dd>
              </div>
              <div>
                <dt>Flat area</dt>
                <dd>{area(result.totals.plan_area_m2)}</dd>
              </div>
              <div>
                <dt>Squares</dt>
                <dd>{result.totals.area_m2 === null ? 'Not available yet' : formatSquares(result.totals.area_m2)}</dd>
              </div>
              <div>
                <dt>With {result.totals.waste_pct}% waste</dt>
                <dd>{area(result.totals.area_with_waste_m2)}</dd>
              </div>
            </dl>
            <div className="tables">
              <LengthsTable result={result} units={units} />
              <table className="numbers">
                <thead>
                  <tr>
                    <th scope="col">Section</th>
                    <th scope="col">Pitch</th>
                    <th scope="col">Area</th>
                  </tr>
                </thead>
                <tbody>
                  {result.sections.map((s) => (
                    <tr key={s.id}>
                      <th scope="row">{s.label}</th>
                      <td>{s.pitch12 === null ? 'Not set' : `${s.pitch12}/12`}</td>
                      <td className="strong">{area(s.area_m2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {estimatedCount(result) > 0 && (
              <p>
                Double lines marked “est.” could not be seen clearly on the photo and are estimated.
                Measure them on site before ordering material.
              </p>
            )}
          </>
        )}
      </article>
    </div>
  )
}
