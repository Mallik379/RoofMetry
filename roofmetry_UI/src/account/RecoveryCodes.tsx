import { useState } from 'react'
import { PRODUCT_NAME } from '../product.ts'

interface Props {
  codes: string[]
  email: string
  onDone: () => void
}

/** Shown once: the server keeps only their hashes. */
export function RecoveryCodes({ codes, email, onDone }: Props) {
  const [copied, setCopied] = useState<string | null>(null)
  async function copy() {
    try {
      await navigator.clipboard.writeText(codes.join('\n'))
      setCopied('Copied.')
    } catch {
      setCopied('The browser did not allow copying. Select the codes and copy them, or print them.')
    }
  }
  return (
    <section className="codes" aria-labelledby="codes">
      <h3 id="codes">Your recovery codes</h3>
      <p>
        They are for a lost phone: each one signs you in once instead of the code from the app. Keep
        them in a safe place. <strong>They are shown only this one time.</strong>
      </p>
      <p className="on-paper">
        {PRODUCT_NAME}, {email}
      </p>
      <ul>
        {codes.map((code) => (
          <li key={code}>
            <code>{code}</code>
          </li>
        ))}
      </ul>
      <div className="buttons">
        <button type="button" className="button plain" onClick={() => void copy()}>
          Copy
        </button>
        <button type="button" className="button plain" onClick={() => window.print()}>
          Print
        </button>
        <button type="button" className="button dark" onClick={onDone}>
          I have saved them
        </button>
      </div>
      <p role="status">{copied}</p>
    </section>
  )
}
