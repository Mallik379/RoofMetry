import { useMemo } from 'react'
import { createPortal } from 'react-dom'
import { useEditor } from './context.ts'
import { edgesOf } from './outline.ts'
import { Arrow, SectionLetter, SectionShape, TypedEdges } from './RoofLines.tsx'

/** The measured roof on the photo. One border or section can stand out. */
export function WholeRoof({ edge, section }: { edge?: string | null; section?: string | null }) {
  const { project, state, viewer, layer } = useEditor()
  const { outline, result } = state
  const edges = useMemo(() => edgesOf(outline), [outline])
  if (!layer) return null
  return createPortal(
    <>
      {outline.sections.map((s) => (
        <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} selected={section === s.id} />
      ))}
      <TypedEdges viewer={viewer} outline={outline} edges={edges} result={result} units={project.display_units} chosen={edge} />
      {outline.sections.map((s) => (
        <g key={s.id}>
          <Arrow viewer={viewer} outline={outline} section={s} />
          <SectionLetter viewer={viewer} outline={outline} section={s} />
        </g>
      ))}
    </>,
    layer,
  )
}
