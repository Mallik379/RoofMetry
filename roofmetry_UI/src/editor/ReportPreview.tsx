import { useCallback, useEffect, useState } from 'react'
import { getReport, reportAddress, type Report } from '../api/reports.ts'
import { useLoad } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { nameOfReport } from './reportWords.ts'

/** The finished PDF, inside the page. */
export function ReportPreview({ report, onClose }: { report: Report; onClose: () => void }) {
  const { data, error } = useLoad(useCallback((s: AbortSignal) => getReport(report.id, s), [report.id]))
  const [address, setAddress] = useState<string | null>(null)
  useEffect(() => {
    if (!data) return
    const made = URL.createObjectURL(data)
    setAddress(made)
    return () => URL.revokeObjectURL(made)
  }, [data])
  return (
    <Dialog title={nameOfReport(report)} onCancel={onClose} wide>
      {error ? (
        <p role="alert">{error.message}</p>
      ) : address ? (
        <iframe src={address} title={`Pages of ${nameOfReport(report).toLowerCase()}`} />
      ) : (
        <p role="status">Loading…</p>
      )}
      <div className="buttons">
        <a className="button plain" href={reportAddress(report.id)} download>
          Download
        </a>
        <button type="button" className="button dark" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  )
}
