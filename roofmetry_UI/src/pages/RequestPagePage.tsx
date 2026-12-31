import { useRef, useState, type FormEvent } from 'react'
import { addSite, changePage, getWebsites, pluginOf, removeSite, type RequestPage, type Site } from '../api/websites.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Ask } from '../components/Ask.tsx'
import { CopyButton } from '../components/CopyButton.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { Switch } from '../components/Switch.tsx'
import { formatChange } from '../dates.ts'
import { SiteSteps } from '../website/SiteSteps.tsx'

const BADGES = {
  working: ['badge confirmed', 'Working'],
  not_proved: ['badge yellow', 'Not proved yet'],
  switched_off: ['badge yellow', 'Switched off'],
} as const

export function RequestPagePage() {
  const { data, error, reload } = useLoad(getWebsites)
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  return (
    <div className="page">
      <h1>Request page</h1>
      {data ? <Websites first={data} /> : <p role="status">Loading…</p>}
    </div>
  )
}

function YourPage({ first }: { first: RequestPage }) {
  const [page, setPage] = useState(first)
  const [slug, setSlug] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const before = page.url.slice(0, -page.slug.length)

  async function change(next: string, open: boolean) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      setPage(await changePage(next, open))
      setSlug(null)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="grey-box" aria-labelledby="your-page">
      <h2 id="your-page">Your page</h2>
      <p className="soft">For companies without a website, or to send by message</p>
      {slug === null ? (
        <>
          <p className="address">{page.url.replace(/^https?:\/\//, '')}</p>
          <div className="buttons">
            <CopyButton text={page.url} what="the address of the page">Copy</CopyButton>
            {page.open && <a className="button plain" href={page.url} target="_blank" rel="noopener">Preview</a>}
            <button type="button" className="button plain" onClick={() => setSlug(page.slug)}>Change the address</button>
          </div>
        </>
      ) : (
        <form noValidate className="form" onSubmit={(e: FormEvent) => { e.preventDefault(); void change(slug, page.open) }}>
          <Field
            label={`Address after ${before.replace(/^https?:\/\//, '')}`} maxLength={60} value={slug} autoFocus
            hint="Small letters, digits and hyphens. Links with the old address stop working."
            onChange={(e) => setSlug(e.target.value)}
          />
          <div className="buttons">
            <button type="submit" className="button dark" disabled={busy}>Save the address</button>
            <button type="button" className="button plain" onClick={() => { setSlug(null); setError(null) }}>Cancel</button>
          </div>
        </form>
      )}
      <Switch
        label="The page is open" about={page.open ? 'Everybody with the address can send a request' : 'Visitors read that the form is not open'}
        on={page.open} disabled={busy} onChange={(open) => void change(page.slug, open)}
      />
      <FormError message={error} />
    </section>
  )
}

function Websites({ first }: { first: { page: RequestPage; sites: Site[] } }) {
  const [sites, setSites] = useState(first.sites)
  const [chosenId, setChosen] = useState<string | null>(null)
  const [domain, setDomain] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [removing, setRemoving] = useState<Site | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  // The one that needs something comes first.
  const chosen = sites.find((s) => s.id === chosenId) ?? sites.find((s) => s.state !== 'working') ?? sites[0]

  async function add(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const site = await addSite(domain)
      setSites([...sites, site])
      setChosen(site.id)
      setDomain('')
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="website-page">
      <div className="stack">
        <YourPage first={first.page} />
        <section className="under-line" aria-labelledby="own-site">
          <h2 id="own-site" ref={heading} tabIndex={-1}>On your own website</h2>
          {sites.length > 0 && (
            <div className="table-scroll">
              <table className="projects">
                <thead>
                  <tr>
                    <th scope="col">Website</th>
                    <th scope="col">State</th>
                    <th scope="col" className="right">Last check</th>
                    <th scope="col"><span className="hidden">Remove</span></th>
                  </tr>
                </thead>
                <tbody>
                  {sites.map((s) => (
                    <tr key={s.id} className={s === chosen ? 'chosen' : ''}>
                      <td>
                        <button type="button" className="link strong" aria-pressed={s === chosen} onClick={() => setChosen(s.id)}>{s.domain}</button>
                      </td>
                      <td><span className={BADGES[s.state][0]}>{BADGES[s.state][1]}</span></td>
                      <td className="right soft">{s.checked_at ? formatChange(s.checked_at) : 'Never'}</td>
                      <td className="right">
                        <button type="button" className="icon-button" aria-label={`Remove ${s.domain}`} title="Remove" onClick={() => setRemoving(s)}>
                          <Icon name="trash" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {chosen && (chosen.state !== 'working' || chosen.problem) && (
            <SiteSteps
              key={chosen.id} site={chosen}
              onChanged={(site) => { setSites(sites.map((s) => (s.id === site.id ? site : s))); setChosen(site.id) }}
            />
          )}
          <form className="find-line" noValidate onSubmit={(e) => void add(e)}>
            <Field
              label="Add a website" placeholder="example.com" autoComplete="off" autoCapitalize="none" spellCheck={false}
              maxLength={300} value={domain} onChange={(e) => setDomain(e.target.value)}
            />
            <button type="submit" className="button plain" disabled={busy}><Icon name="plus" /> Add</button>
          </form>
          <FormError message={error} />
        </section>
      </div>
      {chosen ? (
        <div className="stack">
          <section aria-labelledby="line">
            <h2 id="line">Put the form on a page</h2>
            <p className="soft">Copy this line to the place on {chosen.domain} where the form should appear.</p>
            <pre className="code">{chosen.script}</pre>
            <CopyButton text={chosen.script}>Copy the line</CopyButton>
            {chosen.state !== 'working' && <p className="soft">The form shows up there once the website is proved.</p>}
          </section>
          <section aria-labelledby="wordpress">
            <h2 id="wordpress">WordPress</h2>
            <p className="soft">Install the plugin made for {chosen.domain}, then write this on any page. It also proves the website.</p>
            <pre className="code">[roof_measurement]</pre>
            <a className="button plain" href={pluginOf(chosen.id)} download>Download the plugin</a>
          </section>
        </div>
      ) : (
        <section className="stack">
          <h2>Put the form on a page</h2>
          <p className="soft">Add your website first. Then you get the line for your page, and a plugin for WordPress.</p>
        </section>
      )}
      {removing && (
        <Ask
          title={`Remove ${removing.domain}?`}
          words="The form disappears from that website at once. Requests that came from it stay."
          yes="Remove the website" danger act={() => removeSite(removing.id)}
          onNo={() => setRemoving(null)}
          onDone={() => {
            setSites(sites.filter((s) => s.id !== removing.id))
            setRemoving(null)
            heading.current?.focus()
          }}
        />
      )}
    </div>
  )
}
