import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { useFormOpen } from '../customer/useFormOpen.ts'

/** The same form as for visitors. It knows who is signed in, and tells this page its height
 * and when the request is sent. */
export function NewRequestPage() {
  const open = useFormOpen()
  const frame = useRef<HTMLIFrameElement>(null)
  const [height, setHeight] = useState(700)
  const navigate = useNavigate()

  useEffect(() => {
    const heard = (event: MessageEvent) => {
      if (event.origin !== location.origin || event.source !== frame.current?.contentWindow) return
      const { formHeight, requestSent } = event.data as { formHeight?: number; requestSent?: boolean }
      if (formHeight) setHeight(Math.min(Math.ceil(formHeight), 6000))
      if (requestSent) void navigate('/my-requests', { state: { sent: true } })
    }
    addEventListener('message', heard)
    return () => removeEventListener('message', heard)
  }, [navigate])

  return (
    <div className="page">
      <h1>New request</h1>
      {open === null && <p role="status">Loading…</p>}
      {open === false && <p>The company does not take requests here at the moment.</p>}
      {open && <iframe ref={frame} className="form-frame" src="/api/my/form/page" title="The form for a new request" style={{ height }} />}
    </div>
  )
}
