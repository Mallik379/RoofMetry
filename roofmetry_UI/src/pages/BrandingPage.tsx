import { useEffect, useState, type FormEvent } from 'react'
import { getCompany, logoAddress, putLogo, removeLogo, saveCompany, type Company, type Materials } from '../api/company.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { isTooLight, lettersOn, MATERIALS, readAmount, readColour } from '../company/branding.ts'
import { CoverPreview } from '../company/CoverPreview.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'

const COLOURS = [
  ['Green', '#14532d'], ['Blue', '#1d4ed8'], ['Rust', '#9a3412'], ['Black', '#1b1d1a'],
] as const

export function BrandingPage() {
  const { data, error, reload } = useLoad(getCompany)
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  return (
    <div className="page">
      <h1>Branding</h1>
      {data ? <BrandingForm company={data} /> : <p role="status">Loading…</p>}
    </div>
  )
}

const typed = (materials: Materials) =>
  Object.fromEntries(MATERIALS.map(({ key }) => [key, String(materials[key])])) as Record<keyof Materials, string>

function BrandingForm({ company }: { company: Company }) {
  const { state, signedIn } = useAuth()
  const [name, setName] = useState(company.name)
  const [contact, setContact] = useState(company.contact)
  const [colour, setColour] = useState(company.brand_colour)
  const [amounts, setAmounts] = useState(() => typed(company.materials))
  const [logo, setLogo] = useState(company.logo_tag)
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [done, setDone] = useState('')

  const read = readColour(colour)
  // While a colour is being typed, the preview keeps the last whole one.
  const [shown, setShown] = useState(company.brand_colour)
  useEffect(() => {
    if (read) setShown(read)
  }, [read])
  const wrong = MATERIALS.filter((m) => readAmount(amounts[m.key], m.most) === null)

  async function run(work: () => Promise<string>) {
    setBusy(true)
    setProblem(null)
    setDone('')
    try {
      setDone(await work())
    } catch (caught) {
      setProblem(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setChecked(true)
    setDone('')
    if (!name.trim() || !read || wrong.length > 0) return
    void run(async () => {
      const saved = await saveCompany({
        name,
        contact,
        brand_colour: read,
        materials: Object.fromEntries(
          MATERIALS.map((m) => [m.key, readAmount(amounts[m.key], m.most)]),
        ) as unknown as Materials,
      })
      setName(saved.name)
      setContact(saved.contact)
      setColour(saved.brand_colour)
      if (state.kind === 'in') {
        // The menu shows the new name at once.
        signedIn({ ...state.me, company: { ...state.me.company, name: saved.name } })
      }
      return 'Saved. Reports you make from now on look like this.'
    })
  }

  return (
    <div className="two-parts branding">
      <form className="form" noValidate onSubmit={submit}>
        <Field
          label="Company name"
          autoComplete="organization"
          maxLength={120}
          value={name}
          error={checked && !name.trim() ? 'Enter the name of your company.' : null}
          onChange={(e) => setName(e.target.value)}
        />
        <Field
          label="Contact line"
          optional
          maxLength={200}
          hint="For example your phone and email. It stands on the cover of each report."
          value={contact}
          onChange={(e) => setContact(e.target.value)}
        />
        <fieldset>
          <legend>Logo</legend>
          <div className="buttons">
            <label className={busy ? 'button plain off' : 'button plain'}>
              <Icon name="upload" />
              {logo ? 'Choose another picture' : 'Choose a picture'}
              <input
                type="file"
                className="hidden"
                accept="image/png,image/jpeg,image/webp"
                disabled={busy}
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  e.target.value = ''
                  if (file) {
                    void run(async () => {
                      setLogo((await putLogo(file)).logo_tag)
                      return 'The logo is saved.'
                    })
                  }
                }}
              />
            </label>
            {logo && (
              <button
                type="button"
                className="button plain"
                disabled={busy}
                onClick={() =>
                  void run(async () => {
                    await removeLogo()
                    setLogo(null)
                    return 'The logo is removed.'
                  })
                }
              >
                Remove the logo
              </button>
            )}
          </div>
          <p className="hint">PNG, JPEG or WebP, up to 5 MB. It is saved at once.</p>
        </fieldset>
        <div>
          <div className="colours">
            {COLOURS.map(([title, value]) => (
              <button
                key={value}
                type="button"
                className="colour"
                title={title}
                aria-label={title}
                aria-pressed={read === value}
                style={{ background: value }}
                onClick={() => setColour(value)}
              />
            ))}
            <Field
              label="Colour"
              spellCheck={false}
              value={colour}
              error={!read && checked ? 'Type a colour such as #14532d.' : null}
              onChange={(e) => setColour(e.target.value)}
            />
          </div>
          {read && isTooLight(read) && (
            <p className="advice warning" role="status">
              This colour is too light for white text.{' '}
              {lettersOn(read) === '#000000'
                ? 'The report uses black letters on it.'
                : 'Choose a darker one, so that the titles of the report are easy to read.'}
            </p>
          )}
        </div>
        <fieldset className="under-line materials">
          <legend className="hidden">How much material you use</legend>
          <h2 aria-hidden="true">How much material you use</h2>
          <p className="soft">The report works out how much to order with these numbers.</p>
          {MATERIALS.map((m) => {
            const bad = checked && wrong.includes(m)
            return (
              <div key={m.key} className="field">
                <div className="waste">
                  <label htmlFor={m.key}>{m.label}</label>
                  <input
                    id={m.key}
                    inputMode="decimal"
                    autoComplete="off"
                    value={amounts[m.key]}
                    aria-invalid={bad || undefined}
                    aria-describedby={`${m.key}-unit`}
                    onChange={(e) => setAmounts({ ...amounts, [m.key]: e.target.value })}
                  />
                  <span id={`${m.key}-unit`} className="unit">{m.unit}</span>
                </div>
                {bad && (
                  <p className="field-error">
                    Type a number above 0, up to {m.most.toLocaleString('en-US')}.
                  </p>
                )}
              </div>
            )
          })}
        </fieldset>
        <FormError message={problem} />
        <button type="submit" className="button dark" disabled={busy}>
          Save
        </button>
        <p role="status">{done}</p>
      </form>
      <CoverPreview
        name={name.trim() || company.name}
        contact={contact.trim()}
        colour={shown}
        logo={logo && logoAddress(logo)}
      />
    </div>
  )
}
