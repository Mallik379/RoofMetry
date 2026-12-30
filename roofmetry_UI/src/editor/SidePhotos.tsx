/** Photos of the four sides of the house, for the report. */
import { useCallback, useState } from 'react'
import {
  listSidePhotos, putSidePhoto, removeSidePhoto, sidePhotoAddress, SIDES, type Side,
} from '../api/reports.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'

const NAMES: Record<Side, string> = { north: 'North', south: 'South', east: 'East', west: 'West' }

export function SidePhotos({ projectId }: { projectId: string }) {
  const list = useLoad(useCallback((s: AbortSignal) => listSidePhotos(projectId, s), [projectId]))
  const [busy, setBusy] = useState<Side | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  async function change(side: Side, work: () => Promise<unknown>) {
    setBusy(side)
    setProblem(null)
    try {
      await work()
      list.reload()
    } catch (error) {
      setProblem(`${NAMES[side]}: ${asApiError(error).message}`)
    } finally {
      setBusy(null)
    }
  }

  return (
    <fieldset className="sides">
      <legend>Side photos (optional)</legend>
      <p className="soft">For example from a drone. The next report shows them.</p>
      <ul>
        {SIDES.map((side) => {
          const photo = list.data?.find((p) => p.side === side)
          return (
            <li key={side}>
              <label className="side">
                {photo ? <img src={sidePhotoAddress(projectId, photo)} alt="" /> : <span className="empty" />}
                <span>
                  {busy === side ? 'Saving…' : photo ? `Change ${side}` : `Add ${side}`}
                </span>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  disabled={busy !== null}
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    e.target.value = '' // so the same file can be chosen again
                    if (file) void change(side, () => putSidePhoto(projectId, side, file))
                  }}
                />
              </label>
              {photo && (
                <button
                  type="button"
                  className="remove"
                  disabled={busy !== null}
                  onClick={() => void change(side, () => removeSidePhoto(projectId, side))}
                >
                  Remove<span className="hidden"> {side}</span>
                </button>
              )}
            </li>
          )
        })}
      </ul>
      {(problem ?? list.error) && (
        <p className="advice blocker" role="alert">
          {problem ?? 'The side photos could not be loaded.'}
        </p>
      )}
    </fieldset>
  )
}
