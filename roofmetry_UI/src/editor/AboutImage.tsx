import type { ProjectImage } from '../api/projects.ts'

/** The advice of the server about the picture. It never stops anybody. */
export function AboutImage({ image }: { image: ProjectImage }) {
  const notes = image.quality.notes ?? []
  if (notes.length === 0) return null
  return (
    <section>
      <h3>About this {image.source_kind}</h3>
      {notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
    </section>
  )
}
