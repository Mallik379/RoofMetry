import { useState } from 'react'
import { useLocation } from 'react-router'
import { Icon } from '../components/Icon.tsx'
import { SeveralForm } from '../jobs/SeveralForm.tsx'
import { AddressForm } from '../projects/AddressForm.tsx'
import { readStart, type Start } from '../projects/start.ts'
import { UploadForm } from '../projects/UploadForm.tsx'

const WAYS = [
  { how: 'address', icon: 'search', name: 'Find by address', about: 'Uses free aerial photos' },
  { how: 'upload', icon: 'upload', name: 'Upload a photo or drawing', about: 'Your own image or plan' },
  { how: 'several', icon: 'projects', name: 'Several buildings', about: 'One job, each roof by itself' },
] as const

export function NewProjectPage() {
  const { state } = useLocation()
  // "New project" in the menu leads to this same page: then adding to a job must end.
  return <NewProject key={readStart(state).job?.id ?? 'new'} state={state} />
}

function NewProject({ state }: { state: unknown }) {
  const [start, setStart] = useState<Start>(() => readStart(state))
  const change = (part: Partial<Start>) => setStart((s) => ({ ...s, ...part }))
  const Form = { address: AddressForm, upload: UploadForm, several: SeveralForm }[start.how]
  if (start.job) {
    return (
      <div className="page">
        <h1>Add buildings to {start.job.name}</h1>
        <SeveralForm start={start} onStart={change} />
      </div>
    )
  }
  return (
    <div className="page">
      <h1>New project</h1>
      <fieldset className="how">
        <legend className="hidden">How do you want to start?</legend>
        <div className="choices">
          {WAYS.map((w) => (
            <label key={w.how} className="choice">
              <Icon name={w.icon} size={26} />
              <span>
                <span className="strong">{w.name}</span>
                <span className="soft">{w.about}</span>
              </span>
              <input
                type="radio"
                name="how"
                aria-label={w.name}
                checked={start.how === w.how}
                onChange={() => change({ how: w.how })}
              />
            </label>
          ))}
        </div>
      </fieldset>
      <Form start={start} onStart={change} />
    </div>
  )
}
