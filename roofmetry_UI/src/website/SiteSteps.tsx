import { useState } from 'react'
import { checkSite, type Site } from '../api/websites.ts'
import { asApiError } from '../api/useLoad.ts'
import { CopyButton } from '../components/CopyButton.tsx'
import { FormError } from '../components/Field.tsx'

function save(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([`${text}\n`], { type: 'text/plain' }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** What is still missing for one website, and what to do about it. */
export function SiteSteps({ site, onChanged }: { site: Site; onChanged: (site: Site) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const file = site.proof.path.split('/').at(-1)!
  const folder = site.proof.path.split('/').at(-2)!

  async function check() {
    setBusy(true)
    setError(null)
    try {
      onChanged(await checkSite(site.id))
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="advice stack" aria-label={`To finish ${site.domain}`}>
      <h3>To finish {site.domain}</h3>
      <p className="strong" role="status">{site.problem}</p>
      <ol className="steps">
        <li>
          Download the file <code>{file}</code>. It holds one line that only you can get here.{' '}
          <span className="buttons">
            <button type="button" className="button plain" onClick={() => save(file, site.proof.content)}>Download the file</button>
            <CopyButton text={site.proof.content}>Copy the line</CopyButton>
          </span>
        </li>
        <li>
          Put it into the folder <code>{folder}</code> of the website, so that{' '}
          <code>https://{site.domain}{site.proof.path}</code> shows that line. With the WordPress plugin you skip this step.
        </li>
        <li>
          Then press “Check again”.
        </li>
      </ol>
      <FormError message={error} />
      <div className="buttons">
        <button type="button" className="button dark" disabled={busy} onClick={() => void check()}>
          {busy ? 'Looking…' : 'Check again'}
        </button>
      </div>
    </section>
  )
}
