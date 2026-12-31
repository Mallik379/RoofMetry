import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'
import { listProjects } from '../api/projects.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import {
  askExport, closeCompany, eraseProject, exportAddress, getWouldGo, getYourData, keepCompany, saveKeep, type YourData,
} from '../api/yourData.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { AskPassword } from '../data/AskPassword.tsx'
import { amounts, size, timeName, timesWith } from '../data/words.ts'
import { formatChange, formatDay } from '../dates.ts'

interface Part {
  data: YourData
  reload: () => void
}

export function YourDataPage() {
  const { state } = useAuth()
  const { data, error, reload } = useLoad(getYourData)
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  if (!data || state.kind !== 'in') return <p className="loading" role="status">Loading…</p>
  const company = state.me.company.name
  return (
    <div className="page">
      <h1>Your data</h1>
      {data.erased_on && <Closing company={company} day={data.erased_on} reload={reload} />}
      <div className="website-page halves">
        <Exports data={data} reload={reload} />
        <Keep key={String(data.keep_days)} data={data} reload={reload} />
      </div>
      <EraseOne reload={reload} />
      {!data.erased_on && <Close company={company} data={data} reload={reload} />}
    </div>
  )
}

const ASK_AGAIN_MS = 3000

function Exports({ data, reload }: Part) {
  const [search] = useSearchParams()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const working = data.exports.some((e) => e.state === 'queued' || e.state === 'running')
  const fromEmail = search.get('export')
  const gone = fromEmail !== null && !data.exports.some((e) => e.id === fromEmail)

  useEffect(() => {
    if (!working) return
    const timer = setInterval(reload, ASK_AGAIN_MS)
    return () => clearInterval(timer)
  }, [working, reload])

  async function ask() {
    setBusy(true)
    setError(null)
    try {
      await askExport()
      reload()
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="export">
      <h2 id="export">Take everything with you</h2>
      <p className="soft">All projects, photos, reports and customers in one ZIP file.</p>
      {gone && !working && <p className="advice" role="alert">The export of that email does not exist any more. Make a new one.</p>}
      {data.exports.map((e) => (
        <div key={e.id} className="export-line">
          <span>Export: {formatChange(e.created_at)}</span>
          {e.state === 'ready' ? (
            <>
              <span className="soft">{size(e.size_bytes ?? 0)}, ready until {formatDay(e.expires_at!)}</span>
              <a className="button dark" href={exportAddress(e.id)} download><Icon name="download" /> Download</a>
            </>
          ) : e.state === 'failed' ? <span role="alert">It did not work. Please try again.</span>
            : (
              <span role="status">
                {e.state === 'queued' ? 'Waiting to start…' : 'Being made…'} You also get an email, so you can leave this page.
              </span>
            )}
        </div>
      ))}
      <FormError message={error} />
      {!working && (
        <button type="button" className={data.exports.some((e) => e.state === 'ready') ? 'button plain' : 'button dark'} disabled={busy} onClick={() => void ask()}>
          Prepare {data.exports.length ? 'a new' : 'the'} export
        </button>
      )}
      {!working && data.exports.length > 0 && <p className="soft">A new export replaces the one before.</p>}
    </section>
  )
}

function Keep({ data, reload }: Part) {
  const [days, setDays] = useState(data.keep_days)
  const [asking, setAsking] = useState(false)
  return (
    <section aria-labelledby="keep">
      <h2 id="keep">How long to keep projects</h2>
      <div className="field">
        <label htmlFor="keep-days">Erase projects after</label>
        <select id="keep-days" value={days ?? ''} onChange={(e) => setDays(e.target.value ? Number(e.target.value) : null)}>
          <option value="">Never</option>
          {timesWith(data.keep_days).map((d) => <option key={d} value={d}>{timeName(d)}</option>)}
        </select>
      </div>
      <p className="soft">The time starts again whenever a project is used. Requests that never became a project go too.</p>
      <button type="button" className="button plain" disabled={days === data.keep_days} onClick={() => setAsking(true)}>Save</button>
      {asking && (days === null ? (
        <AskPassword
          title="Keep projects without a limit?" yes="Never erase" no="Leave it as it is" danger={false}
          act={(p) => saveKeep(null, p)} onNo={() => setAsking(false)} onDone={() => { setAsking(false); reload() }}
        >
          <p>Nothing is erased by itself any more.</p>
        </AskPassword>
      ) : (
        <AskKeep days={days} onNo={() => setAsking(false)} onDone={() => { setAsking(false); reload() }} />
      ))}
    </section>
  )
}

/** Says first what this time costs right now. Without that number nothing can be saved. */
function AskKeep({ days, onDone, onNo }: { days: number; onDone: () => void; onNo: () => void }) {
  const { data, error } = useLoad(useCallback((s: AbortSignal) => getWouldGo(days, s), [days]))
  if (error && !data) return <FormError message={error.message} />
  if (!data) return <p role="status">Counting…</p>
  const some = data.projects + data.requests > 0
  return (
    <AskPassword
      title={`Erase projects after ${timeName(days)}?`} yes={some ? `Erase after ${timeName(days)}` : 'Save'} no="Leave it as it is"
      danger={some} act={(p) => saveKeep(days, p)} onNo={onNo} onDone={onDone}
    >
      <p className="strong">
        {some ? `${amounts(data)} are older than that. They are erased today.` : 'Nothing is that old now, so nothing is erased today.'}
      </p>
      <p>From then on each project goes when it was not used for {timeName(days)}, with its photos, drawings, reports and the customer’s details. No email comes before, and nobody can bring them back.</p>
    </AskPassword>
  )
}

function EraseOne({ reload }: { reload: () => void }) {
  const projects = useLoad(listProjects)
  const [id, setId] = useState('')
  const [asking, setAsking] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const project = projects.data?.find((p) => p.id === id)
  return (
    <section className="under-line stack" aria-labelledby="erase-one">
      <h2 id="erase-one">Erase one project</h2>
      <p className="soft">For a customer who asks you to remove their data. It removes more than “Delete”: also emails, messages and older exports that name them.</p>
      {done && <p className="advice good" role="status">{done}</p>}
      <FormError message={projects.error && !projects.data ? projects.error.message : null} />
      <div className="erase-one">
        <div className="field">
          <label htmlFor="erase-project">Project</label>
          <select id="erase-project" value={id} onChange={(e) => { setId(e.target.value); setDone(null) }}>
            <option value="">Choose…</option>
            {projects.data?.map((p) => <option key={p.id} value={p.id}>{p.name}{p.address && p.address !== p.name ? `, ${p.address}` : ''}</option>)}
          </select>
        </div>
        <button type="button" className="button danger" disabled={!project} onClick={() => setAsking(true)}>Erase the project</button>
      </div>
      {asking && project && (
        <AskPassword
          title={`Erase “${project.name}”?`} yes="Erase it for good" no="Keep it" act={(p) => eraseProject(project.id, p)}
          onNo={() => setAsking(false)}
          onDone={() => { setAsking(false); setId(''); setDone(`“${project.name}” is erased.`); projects.reload(); reload() }}
        >
          <p>You lose its photos and drawings, the drawn roof, all measurements and reports, and the name, address, email and phone of the customer. The follow link of the customer ends, and exports made before are erased too.</p>
          <p>Payments stay, because the books need them. Nobody can bring the rest back.</p>
        </AskPassword>
      )}
    </section>
  )
}

function Close({ company, data, reload }: Part & { company: string }) {
  const [asking, setAsking] = useState(false)
  return (
    <section className="under-line stack" aria-labelledby="close">
      <h2 id="close">Close the company</h2>
      <p className="soft">
        Everything is erased after 30 days: projects, photos, reports, customers and the team. Until then you can change your mind. We ask for your password.
      </p>
      <div><button type="button" className="button danger" onClick={() => setAsking(true)}>Close {company}</button></div>
      {asking && (
        <AskPassword
          title={`Close ${company}?`} yes={`Close ${company}`} no="Keep the company" act={closeCompany}
          onNo={() => setAsking(false)} onDone={() => { setAsking(false); reload() }}
        >
          <p className="strong">In 30 days you lose {amounts(data)}, with all photos, drawings, reports, customers, and the access of the whole team.</p>
          <p>Your request page closes at once. Everything else goes on until that day, and until then every owner can keep the company. After it nobody can bring anything back.</p>
        </AskPassword>
      )}
    </section>
  )
}

function Closing({ company, day, reload }: { company: string; day: string; reload: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function keep() {
    setBusy(true)
    setError(null)
    try {
      await keepCompany()
      reload()
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }
  return (
    <section className="advice warning stack" aria-label="The company is closed">
      <p><span className="strong">{company} is closed. Everything is erased on {formatDay(day)}.</span> Until then you can keep the company, or take everything with you.</p>
      <FormError message={error} />
      <div><button type="button" className="button dark" disabled={busy} onClick={() => void keep()}>Keep the company</button></div>
    </section>
  )
}
