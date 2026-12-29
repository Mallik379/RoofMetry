import { useCallback, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { imageUrl, type ProjectDetail, type ProjectImage } from '../api/projects.ts'
import { Icon } from '../components/Icon.tsx'
import { ImageViewer } from '../viewer/ImageViewer.tsx'
import type { Point } from '../viewer/view.ts'
import { useViewer } from '../viewer/useViewer.ts'
import { EditorContext, useKeys, type EditorParts, type StepId, type Tool } from './context.ts'
import { CheckStep } from './CheckStep.tsx'
import { DrawStep } from './DrawStep.tsx'
import { openEdges } from './hidden.ts'
import { edgesOf } from './outline.ts'
import { PitchStep } from './PitchStep.tsx'
import { SaveLine } from './SaveLine.tsx'
import { ScaleStep } from './ScaleStep.tsx'
import type { StoreState } from './store.ts'
import { hasDirection } from './slopes.ts'
import { useStore } from './useStore.ts'

const STEPS: { id: StepId; name: string; Panel: () => React.ReactNode }[] = [
  { id: 'scale', name: 'Scale', Panel: ScaleStep },
  { id: 'draw', name: 'Draw', Panel: DrawStep },
  { id: 'pitch', name: 'Pitch', Panel: PitchStep },
  { id: 'check', name: 'Check edges', Panel: CheckStep },
]

function isDone(step: StepId, { outline, result }: StoreState): boolean {
  if (step === 'scale') return outline.references.length >= 2
  const drawn = outline.sections.length > 0
  if (step === 'draw') return drawn
  if (step === 'check') return drawn && result !== null && openEdges(outline, result).length === 0
  return drawn && outline.sections.every((s) => s.pitch12 !== null && hasDirection(s))
}

export function Editor({ project, image }: { project: ProjectDetail; image: ProjectImage }) {
  const viewer = useViewer(image.width_px, image.height_px)
  const { store, state } = useStore(project)
  const [layer, setLayer] = useState<SVGGElement | null>(null)
  const [tools, setTools] = useState<HTMLElement | null>(null)
  const [magnify, setMagnify] = useState<Point | null>(null)
  const [tool, setTool] = useState<Tool | null>(null)
  const [query, setQuery] = useSearchParams()
  const [first] = useState<StepId>(STEPS.find((s) => !isDone(s.id, state))?.id ?? STEPS.at(-1)!.id)
  const wanted = query.get('step')
  const step = STEPS.find((s) => s.id === wanted) ?? STEPS.find((s) => s.id === first)!

  const goTo = useCallback(
    (id: StepId) => void setQuery({ step: id }, { replace: true }),
    [setQuery],
  )
  useKeys((event) => {
    if (!(event.ctrlKey || event.metaKey)) return
    const key = event.key.toLowerCase()
    if (key === 'z') (event.shiftKey ? store.redo : store.undo)()
    else if (key === 'y') store.redo()
    else return
    return true
  })

  const parts = useMemo<EditorParts>(
    () => ({ project, image, store, state, viewer, goTo, layer, tools, setMagnify, setTool }),
    [project, image, store, state, viewer, goTo, layer, tools],
  )
  const magnifyLines = useMemo(
    () => (magnify ? edgesOf(state.outline).map((e): [Point, Point] => [e.a, e.b]) : []),
    [magnify, state.outline],
  )
  return (
    <EditorContext value={parts}>
      <div className="editor">
        <header className="editor-bar">
          <Link to="/projects" aria-label="Back to the projects" title="Back to the projects">
            <Icon name="back" />
          </Link>
          <h1>{project.name}</h1>
          <SaveLine store={store} save={state.save} message={state.message} />
          <nav aria-label="Steps">
            {STEPS.map((s) => (
              <button
                key={s.id}
                type="button"
                aria-current={s === step ? 'step' : undefined}
                onClick={() => goTo(s.id)}
              >
                {isDone(s.id, state) && s !== step && <Icon name="check" size={16} />}
                {s.name}
              </button>
            ))}
          </nav>
          <div className="history">
            <button type="button" aria-label="Undo" title="Undo (Ctrl+Z)" disabled={!state.canUndo} onClick={store.undo}>
              <Icon name="undo" />
            </button>
            <button type="button" aria-label="Redo" title="Redo (Ctrl+Shift+Z)" disabled={!state.canRedo} onClick={store.redo}>
              <Icon name="redo" />
            </button>
          </div>
        </header>
        <ImageViewer
          viewer={viewer}
          url={imageUrl(project)}
          brightUrl={imageUrl(project, 'brightened')}
          tools={<div ref={setTools} />}
          magnify={magnify}
          magnifyLines={magnifyLines}
          {...tool}
        >
          <g ref={setLayer} />
        </ImageViewer>
        <aside className="panel" aria-label={step.name} key={step.id}>
          {image.page_count > 1 && state.revision === 0 && state.save === 'saved' && (
            <p className="soft">
              Page {image.page} of {image.page_count}.{' '}
              <Link to={`/projects/${project.id}/page`}>Choose another page</Link>
            </p>
          )}
          <step.Panel />
        </aside>
      </div>
    </EditorContext>
  )
}
