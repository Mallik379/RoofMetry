import { createContext, useContext, useEffect, useLayoutEffect, useRef } from 'react'
import type { ProjectDetail, ProjectImage } from '../api/projects.ts'
import type { ProductId } from '../api/takeoffs.ts'
import type { ToolEvents } from '../viewer/ImageViewer.tsx'
import type { Viewer } from '../viewer/useViewer.ts'
import type { Point } from '../viewer/view.ts'
import type { EditorStore, StoreState } from './store.ts'

export const STEP_NAMES: Record<StepId, string> = {
  photo: 'Photo',
  scale: 'Scale',
  draw: 'Draw',
  pitch: 'Pitch',
  check: 'Check edges',
  results: 'Results',
  gutter: 'Gutters',
  fascia: 'Fascia',
  siding: 'Siding',
  commercial: 'Commercial',
  report: 'Report',
}

export type StepId =
  | 'photo' | 'scale' | 'draw' | 'pitch' | 'check' | 'results' | ProductId | 'report'

export interface Tool extends ToolEvents {
  cursor?: string
  /** Arrow keys move a cross on the image and Enter clicks there. */
  crosshair?: boolean
}

export interface EditorParts {
  project: ProjectDetail
  image: ProjectImage
  /** The server changed something about the project other than the drawing. */
  onProject: (project: ProjectDetail) => void
  /** The photo that is only looked at; null shows the one in use. */
  look: string | null
  setLook: (image: string | null) => void
  store: EditorStore
  state: StoreState
  viewer: Viewer
  goTo: (step: StepId) => void
  /** Where a step draws its lines, over the image. */
  layer: SVGGElement | null
  /** Where a step puts its buttons, over the image. */
  tools: HTMLElement | null
  /** Where a product puts its options, left of the image. */
  left: HTMLElement | null
  /** Shows the magnifier around this image point. */
  setMagnify: (at: Point | null) => void
  setTool: (tool: Tool | null) => void
}

export const EditorContext = createContext<EditorParts | null>(null)

export function useEditor(): EditorParts {
  const parts = useContext(EditorContext)
  if (!parts) throw new Error('useEditor needs the Editor')
  return parts
}

/** What the pointer does on the image while this step is open. */
export function useTool(tool: Tool): void {
  const { setTool } = useEditor()
  const latest = useRef(tool)
  useLayoutEffect(() => {
    latest.current = tool
  })
  const { cursor, crosshair } = tool
  useEffect(() => {
    setTool({
      cursor,
      crosshair,
      onClick: (...args) => latest.current.onClick?.(...args),
      onDoubleClick: (...args) => latest.current.onDoubleClick?.(...args),
      onHover: (...args) => latest.current.onHover?.(...args),
    })
    return () => setTool(null)
  }, [setTool, cursor, crosshair])
}

/** Keys that work anywhere in the editor, except while typing or in a dialog. */
export function useKeys(handler: (event: KeyboardEvent) => boolean | void): void {
  const latest = useRef(handler)
  useLayoutEffect(() => {
    latest.current = handler
  })
  useEffect(() => {
    const down = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return
      const on = event.target instanceof Element ? event.target : null
      if (on?.closest('input:not([type=checkbox], [type=radio]), select, textarea, dialog')) return
      if ((event.key === 'Enter' || event.key === ' ') && on?.closest('button, a')) return
      if (latest.current(event)) event.preventDefault()
    }
    window.addEventListener('keydown', down)
    return () => window.removeEventListener('keydown', down)
  }, [])
}
