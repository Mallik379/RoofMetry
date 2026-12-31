import { useEffect, useRef, useState } from 'react'
import { useBlocker } from 'react-router'
import { CopyButton } from './CopyButton.tsx'
import { Dialog } from './Dialog.tsx'

/** A secret that is shown this one time. Leaving asks whether it was copied: by a link, by
 * the back button, by closing the tab, or with "Done". Only one of these at a time. */
export function ShownOnce({ title, secret, children, onDone }: {
  title: string
  secret: string
  children: React.ReactNode
  onDone: () => void
}) {
  const [copied, setCopied] = useState(false)
  const [asking, setAsking] = useState(false)
  const blocker = useBlocker(!copied)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  useEffect(() => {
    if (copied) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    addEventListener('beforeunload', warn)
    return () => removeEventListener('beforeunload', warn)
  }, [copied])

  const stay = () => {
    setAsking(false)
    blocker.reset?.()
  }
  return (
    <section className="advice yellow" aria-label={title}>
      <h3 ref={heading} tabIndex={-1}>{title}</h3>
      <p>It is shown only this once. Copy it now and keep it where nobody else can read it.</p>
      <pre className="code">{secret}</pre>
      {children}
      <div className="buttons">
        <CopyButton text={secret} className="button dark" onCopied={() => setCopied(true)}>Copy</CopyButton>
        <button type="button" className="button plain" onClick={() => (copied ? onDone() : setAsking(true))}>Done</button>
      </div>
      {(asking || blocker.state === 'blocked') && (
        <Dialog title="Did you copy it?" onCancel={stay}>
          <p>Nobody can show it again, also not the support. Without it you have to make a new one.</p>
          <div className="buttons">
            <button type="button" className="button dark" data-first-focus onClick={stay}>Go back and copy it</button>
            <button
              type="button" className="button plain"
              onClick={() => (blocker.state === 'blocked' ? blocker.proceed() : onDone())}
            >
              I have it
            </button>
          </div>
        </Dialog>
      )}
    </section>
  )
}
