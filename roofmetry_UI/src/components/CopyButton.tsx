import { useState } from 'react'

/** Copies a text, and says so. Where the browser refuses, the text is shown to select. */
export function CopyButton({ text, children, what, className = 'button plain', onCopied }: {
  text: string
  children: React.ReactNode
  /** For somebody who hears the button only. */
  what?: string
  className?: string
  onCopied?: () => void
}) {
  const [state, setState] = useState<'copied' | 'refused' | null>(null)
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setState('copied')
      onCopied?.()
    } catch {
      setState('refused')
    }
  }
  return (
    <span className="copy">
      <button type="button" className={className} onClick={() => void copy()}>
        {children}{what && <span className="hidden"> {what}</span>}
      </button>
      <span role="status">{state === 'copied' && 'Copied.'}</span>
      {state === 'refused' && (
        <label>
          The browser did not allow copying. Select the text and copy it.
          <input readOnly value={text} onFocus={(e) => e.target.select()} />
        </label>
      )}
    </span>
  )
}
