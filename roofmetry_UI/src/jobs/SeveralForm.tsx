import { useState } from 'react'
import { AddressForm } from '../projects/AddressForm.tsx'
import type { Start } from '../projects/start.ts'
import { FilesForm } from './FilesForm.tsx'

const FROM = [
  { id: 'photo', name: 'Click them on an aerial photo' },
  { id: 'files', name: 'Add a file for each building' },
] as const

/** Several buildings at once: on one photo, or one file for each. */
export function SeveralForm(props: { start: Start; onStart: (part: Partial<Start>) => void }) {
  const [from, setFrom] = useState<(typeof FROM)[number]['id']>('photo')
  const Form = from === 'photo' ? AddressForm : FilesForm
  return (
    <>
      <fieldset className="how">
        <legend>Where are the buildings?</legend>
        <div className="choices">
          {FROM.map((f) => (
            <label key={f.id} className="choice">
              <input type="radio" name="from" checked={from === f.id} onChange={() => setFrom(f.id)} />
              <span className="strong">{f.name}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <Form {...props} />
    </>
  )
}
