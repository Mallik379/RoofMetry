import { useCallback, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { NextBuilding } from '../jobs/NextBuilding.tsx'
import { imageUrl, type ProjectDetail, type ProjectImage } from '../api/projects.ts'
import { Icon } from '../components/Icon.tsx'
import { ImageViewer } from '../viewer/ImageViewer.tsx'
import { CommercialStep } from '../products/CommercialStep.tsx'
import { FasciaStep } from '../products/FasciaStep.tsx'
import { GuttersStep } from '../products/GuttersStep.tsx'
import { SidingStep } from '../products/SidingStep.tsx'
import type { Point } from '../viewer/view.ts'
import { useViewer } from '../viewer/useViewer.ts'
import { EditorContext, STEP_NAMES, useKeys, type EditorParts, type StepId, type Tool } from './context.ts'
import { CheckStep } from './CheckStep.tsx'
import { DrawStep } from './DrawStep.tsx'
import { openEdges } from './hidden.ts'
import { edgesOf } from './outline.ts'
import { PhotoQuality } from './PhotoQuality.tsx'
import { PhotoStep } from './PhotoStep.tsx'
import { PitchStep } from './PitchStep.tsx'
import { ReportStep } from './ReportStep.tsx'
import { ResultsStep } from './ResultsStep.tsx'
import { SaveLine } from './SaveLine.tsx'
import { ScaleStep } from './ScaleStep.tsx'
import type { StoreState } from './store.ts'
import { hasDirection } from './slopes.ts'
import { useStore } from './useStore.ts'

const STEPS: { id: StepId; Panel: () => React.ReactNode }[] = [
  { id: 'photo', Panel: PhotoStep },
  { id: 'scale', Panel: ScaleStep },
  { id: 'draw', Panel: DrawStep },
  { id: 'pitch', Panel: PitchStep },
  { id: 'check', Panel: CheckStep },
  { id: 'results', Panel: ResultsStep },
  { id: 'gutter', Panel: GuttersStep },
  { id: 'fascia', Panel: FasciaStep },
  { id: 'siding', Panel: SidingStep },
  { id: 'commercial', Panel: CommercialStep },
  { id: 'report', Panel: ReportStep },
]

/** They come after the measurement. They are never "done", and nobody has to open them. */
const AFTER: StepId[] = ['gutter', 'fascia', 'siding', 'commercial', 'report']

function isDone(step: StepId, { outline, result, status, save }: StoreState, hasPhoto: boolean): boolean {
  if (step === 'photo') return hasPhoto
  if (AFTER.includes(step)) return false
  if (step === 'results') return status === 'confirmed' && save === 'saved'
  if (step === 'scale') return outline.references.length >= 2
  const drawn = outline.sections.length > 0
  // An automatic drawing is done only when a person has checked it.
  if (step === 'draw') return drawn && outline.draft !== 'unchecked'
  if (step === 'check') return drawn && result !== null && openEdges(outline, result).length === 0
  return drawn && outline.sections.every((s) => s.pitch12 !== null && hasDirection(s))
}

/** Before a photo is chosen, the first one is shown. All photos of a roof share one grid. */
function imageOf(project: ProjectDetail): ProjectImage {
  if (project.image) return project.image
  const { width_px, height_px } = project.images[0]!
  return { source_kind: 'photo', file_name: '', page: 1, page_count: 1, width_px, height_px, quality: {} }
}

export function Editor({ project: loaded }: { project: ProjectDetail }) {
  const [project, onProject] = useState(loaded)
  const [look, setLook] = useState<string | null>(null)
  const image = useMemo(() => imageOf(project), [project])
  const hasPhoto = project.image !== null
  const viewer = useViewer(image.width_px, image.height_px)
  const { store, state } = useStore(project)
  // The photos of an address project bring their scale with them; it can still be checked.
  const onMap = project.location !== null
  const listed = STEPS.filter((s) => s.id !== (onMap ? 'scale' : 'photo'))
  const [layer, setLayer] = useState<SVGGElement | null>(null)
  const [tools, setTools] = useState<HTMLElement | null>(null)
  const [left, setLeft] = useState<HTMLElement | null>(null)
  const [magnify, setMagnify] = useState<Point | null>(null)
  const [tool, setTool] = useState<Tool | null>(null)
  const [query, setQuery] = useSearchParams()
  const [first] = useState<StepId>(
    listed.find((s) => !AFTER.includes(s.id) && !isDone(s.id, state, hasPhoto))?.id ?? 'results',
  )
  const wanted = query.get('step')
  const allowed = STEPS.filter((s) => (hasPhoto ? onMap || s.id !== 'photo' : s.id === 'photo'))
  const step = allowed.find((s) => s.id === wanted) ?? allowed.find((s) => s.id === first) ?? allowed[0]!
  const at = onMap && step.id === 'scale' ? 'photo' : step.id

  // Undo changes the drawing of the roof, which is not what a product tab shows.
  const product = step.id !== 'report' && AFTER.includes(step.id)

  const goTo = useCallback(
    (id: StepId) => void setQuery({ step: id }, { replace: true }),
    [setQuery],
  )
  useKeys((event) => {
    if (!(event.ctrlKey || event.metaKey) || product) return
    const key = event.key.toLowerCase()
    if (key === 'z') (event.shiftKey ? store.redo : store.undo)()
    else if (key === 'y') store.redo()
    else return
    return true
  })

  const parts = useMemo<EditorParts>(
    () => ({ project, image, onProject, look, setLook, store, state, viewer, goTo, layer, tools, left, setMagnify, setTool }),
    [project, image, look, store, state, viewer, goTo, layer, tools, left],
  )
  const magnifyLines = useMemo(
    () => (magnify ? edgesOf(state.outline).map((e): [Point, Point] => [e.a, e.b]) : []),
    [magnify, state.outline],
  )
  const shown = look ?? (project.images.find((i) => i.selected) ?? project.images[0])?.id
  return (
    <EditorContext value={parts}>
      <div className={product ? 'editor with-options' : 'editor'}>
        <header className="editor-bar">
          <Link to="/projects" aria-label="Back to the projects" title="Back to the projects">
            <Icon name="back" />
          </Link>
          <h1>{project.name}</h1>
          <SaveLine store={store} save={state.save} message={state.message} />
          <nav aria-label="Steps">
            {listed.map((s) => (
              <button
                key={s.id}
                type="button"
                disabled={!hasPhoto && s.id !== 'photo'}
                aria-current={s.id === at ? 'step' : undefined}
                onClick={() => goTo(s.id)}
              >
                {isDone(s.id, state, hasPhoto) && s.id !== at && <Icon name="check" size={16} />}
                {STEP_NAMES[s.id]}
              </button>
            ))}
          </nav>
          <div className="history">
            <button type="button" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!state.canUndo || product} onClick={store.undo}>
              <Icon name="undo" />
            </button>
            <button type="button" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!state.canRedo || product} onClick={store.redo}>
              <Icon name="redo" />
            </button>
          </div>
        </header>
        {product && <section className="panel options" aria-label="Options" ref={setLeft} key={step.id} />}
        <ImageViewer
          viewer={viewer}
          url={imageUrl(project, 'original', shown)}
          brightUrl={imageUrl(project, 'brightened', shown)}
          tools={<div ref={setTools} />}
          magnify={magnify}
          magnifyLines={magnifyLines}
          {...tool}
        >
          <g ref={setLayer} />
        </ImageViewer>
        <aside className="panel" aria-label={STEP_NAMES[step.id]} key={step.id}>
          {project.group && (
            <NextBuilding
              project={project.id}
              job={project.group}
              leave={async () => {
                await store.saveNow()
                return !store.unsaved
              }}
            />
          )}
          {image.page_count > 1 && state.revision === 0 && state.save === 'saved' && (
            <p className="soft">
              Page {image.page} of {image.page_count}.{' '}
              <Link to={`/projects/${project.id}/page`}>Choose another page</Link>
            </p>
          )}
          {step.id !== 'photo' && <PhotoQuality />}
          <step.Panel />
        </aside>
      </div>
    </EditorContext>
  )
}
