import { useEditor } from './context.ts'
import { inWords } from './photos.ts'

const TITLES = { good: 'Photo quality: good', fair: 'Photo quality: fair', poor: 'Photo quality: poor' }

/** How good the photo in use is for the roof as it is drawn now. The server checks it again
 *  with every change. The other steps only speak up when it is poor. */
export function PhotoQuality({ always = false }: { always?: boolean }) {
  const { state } = useEditor()
  const quality = state.result?.photo_quality
  if (!quality || (!always && quality.level !== 'poor')) return null
  const { level, border_visible: seen, reasons, checked_on } = quality
  const facts = inWords(reasons)
  if (seen !== null) {
    const along = checked_on === 'drawing' ? 'of the drawn border' : 'of the roof border'
    facts.unshift(`${Math.round(seen * 100)}% ${along} shows a clear line`)
  }
  return (
    <div className={level === 'poor' ? 'advice warning' : 'advice'} role="status" aria-label="Photo quality">
      <p>
        <span className="strong">{TITLES[level]}.</span>{' '}
        {facts.length > 0 && `${facts.join('. ')}.`}
      </p>
      {level === 'poor' && (
        <p>You can still measure on it, but the numbers may be off. Correct the borders and pitches yourself.</p>
      )}
      <p className="soft">
        {state.save === 'saved'
          ? 'It is checked again after every change to the drawing.'
          : 'Your change is saved first, then the photo is checked again.'}
      </p>
    </div>
  )
}
