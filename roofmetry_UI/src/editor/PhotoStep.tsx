import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate } from 'react-router'
import { imageUrl, pickPhoto, prepareAgain, type ImageChoice } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { MapsLink } from '../components/MapsLink.tsx'
import { useEditor, useTool } from './context.ts'
import { edgesOf } from './outline.ts'
import { PhotoQuality } from './PhotoQuality.tsx'
import { isClearest, isRough, pixelSize, reasonsOf, takenOf, visibleOf } from './photos.ts'
import { PlainEdges } from './RoofLines.tsx'
import { versionOf } from './useStore.ts'

export function PhotoStep() {
  const { project, onProject, store, state, viewer, layer, goTo, look, setLook } = useEditor()
  const { images, location } = project
  const { outline } = state
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const navigate = useNavigate()
  useTool({ cursor: 'default' })
  useEffect(() => () => setLook(null), [setLook]) // the other steps show the photo in use

  const inUse = images.find((i) => i.selected)
  const shown = images.find((i) => i.id === look) ?? inUse ?? images[0]!
  const decided = Object.values(outline.edge_notes).some((n) => n.review)
  const drawn = outline.sections.length > 0
  const onlyRough = images.every(isRough)
  // No photo was good enough, so the app took the best there is.
  const bestOfPoor = inUse?.rating.usable === false && images.every((i) => i.rating.usable === false)
  const pixel = shown.source_m_per_px ?? shown.m_per_px

  async function use() {
    setAsking(false)
    setBusy(true)
    setError(null)
    try {
      const changed = await store.act((revision) => pickPhoto(project.id, shown.id, revision))
      if (!changed) return
      store.replace(versionOf(changed))
      onProject(changed)
      setLook(null)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  /** Asks the photo server of the area again; the rough photo makes room for its photos. */
  async function lookAgain() {
    setBusy(true)
    setError(null)
    try {
      await prepareAgain(project.id)
      void navigate(0)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  function why(photo: ImageChoice): string {
    const visible = visibleOf(photo)
    if (photo.selected && visible && isClearest(photo, images)) return `Picked because ${visible}`
    return [visible, ...reasonsOf(photo)].filter(Boolean).join('. ') || 'Nothing special is known about it'
  }

  return (
    <>
      {layer && createPortal(
        <PlainEdges
          viewer={viewer} outline={outline} edges={edgesOf(outline)} result={null}
          units={project.display_units} labels={false}
        />,
        layer,
      )}
      <h2>
        {!inUse
          ? onlyRough ? 'Only a rough photo was found' : 'Choose a photo yourself'
          : shown !== inUse
            ? `Looking at ${takenOf(shown)}`
            : onlyRough ? 'Only a rough photo was found'
            : bestOfPoor ? 'No good photo was found'
            : isClearest(inUse, images) ? 'This photo shows the borders best' : 'The photo in use'}
      </h2>
      <p className="soft">
        {bestOfPoor
          ? 'The app uses the best one there is, so you can see and measure the roof. For an exact measurement, upload your own photo.'
          : inUse
          ? 'Click another photo to look at it. Nothing changes until you choose “Use this photo”.'
          : onlyRough
            ? 'You can use it for a rough estimate, or upload your own photo for an exact measurement.'
            : 'The app picked none, because no photo shows the roof well enough. Below you see what is wrong with each.'}
      </p>
      <fieldset className="photos" disabled={busy}>
        <legend className="hidden">Photos of this roof</legend>
        {images.map((photo) => (
          <label key={photo.id} className="choice">
            <input
              type="radio"
              name="photo"
              className="hidden"
              aria-label={takenOf(photo)}
              checked={photo === shown}
              onChange={() => setLook(photo.id)}
            />
            <img src={imageUrl(project, 'original', photo.id)} alt="" loading="lazy" />
            <span>
              <span className="strong">{takenOf(photo)}</span>
              <span className="soft">{why(photo)}</span>
              {photo.selected && <span className="badge yellow">In use</span>}
            </span>
          </label>
        ))}
      </fieldset>
      {shown === inUse && <PhotoQuality always />}
      {isRough(shown) && (
        <p className="advice warning">
          <span className="strong">Good for a rough estimate only.</span> Do not order material from
          it: the borders are blurry, and nobody knows when the photo was taken.
        </p>
      )}
      {error && <p className="advice blocker" role="alert">{error}</p>}
      {shown !== inUse && (
        <button
          type="button"
          className="button dark wide"
          disabled={busy}
          onClick={() => (decided ? setAsking(true) : void use())}
        >
          {busy ? 'Changing the photo…' : 'Use this photo'}
        </button>
      )}
      {inUse && shown !== inUse && (
        <button type="button" className="button plain wide" disabled={busy} onClick={() => setLook(null)}>
          Back to the photo in use
        </button>
      )}
      {location?.can_look_again && state.revision === project.revision && (
        <button type="button" className="button plain wide" disabled={busy} onClick={() => void lookAgain()}>
          Look for better photos again
        </button>
      )}
      {(!inUse || bestOfPoor) && (
        <Link
          to="/projects/new"
          state={{ start: { how: 'upload', name: project.name, address: project.address, units: project.display_units } }}
          className="button plain wide"
        >
          Upload your own photo or drawing
        </Link>
      )}
      {location && <MapsLink lon={location.lon} lat={location.lat} />}
      {location?.prep.error && <p className="advice">{location.prep.error}</p>}
      <section>
        <h3>Scale</h3>
        <p>
          The scale comes from the map, so no known length is needed.
          {pixel !== null &&
            ` One pixel is ${pixelSize(pixel)} on the roof. Borders cannot be placed more precisely than that.`}
        </p>
        {inUse && (
          <button type="button" className="link" onClick={() => goTo('scale')}>
            Check the scale with a length you know
          </button>
        )}
      </section>
      {shown.attribution && <p className="soft">Photo: {shown.attribution}</p>}
      {inUse && shown === inUse && (
        <button type="button" className="button dark wide" onClick={() => goTo('draw')}>
          {drawn ? 'Next, check the drawing' : 'Next, draw the roof'}
        </button>
      )}
      {asking && (
        <Dialog title="Use this photo?" onCancel={() => setAsking(false)}>
          <p>
            You decided about some edges on the photo in use. Those decisions are cleared, because
            the edges look different on this one. The drawn roof stays where it is.
          </p>
          <div className="buttons">
            <button type="button" className="button dark" onClick={() => void use()}>
              Use this photo
            </button>
            <button type="button" className="button plain" data-first-focus onClick={() => setAsking(false)}>
              Keep the photo in use
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}
