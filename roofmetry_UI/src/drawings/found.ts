/** Plain functions for what was found in a drawing. No React in here. */
import type { FoundFace, Proposals } from '../api/proposals.ts'
import { addSection, contains, findSnap, middleOf, newId, pointsOf } from '../editor/outline.ts'
import { setPitch } from '../editor/slopes.ts'
import type { Outline, Section } from '../editor/types.ts'
import type { Point } from '../viewer/view.ts'

/** Corners this close are the same one; the reader rounds them to hundredths. */
const SAME_PX = 1.5

export const pointsOfFace = (found: Proposals, face: FoundFace): Point[] =>
  face.corners.flatMap((id) => found.corners[id] ?? [])

/** The section that covers the face, added from it or drawn by hand. It still counts as
 * added after a corner was corrected. */
export function sectionOver(outline: Outline, points: Point[]): Section | null {
  const middle = middleOf(points)
  return outline.sections.find((s) => contains(pointsOf(outline, s), middle)) ?? null
}

/** Adds the faces that no section covers yet, each with the pitch written for it. */
export function addFaces(outline: Outline, found: Proposals, faces: FoundFace[]): Outline {
  let next = outline
  for (const face of faces) {
    const points = pointsOfFace(found, face)
    if (sectionOver(next, points)) continue
    const before = next
    const { outline: added, id } = addSection(
      before, points.map((at) => ({ at, snap: findSnap(before, at, SAME_PX) })),
    )
    if (id) next = face.pitch12 === null ? added : setPitch(added, id, face.pitch12)
  }
  return next
}

/** Sets the found scale: two lengths, like those a person draws. */
export function takeScale(outline: Outline, scale: NonNullable<Proposals['scale']>): Outline {
  const references = [...outline.references]
  for (const r of scale.references) {
    references.push({ ...r, id: newId('r', references.map((x) => x.id)) })
  }
  return { ...outline, references }
}

export function scaleWords({ scale, dimensions, warnings }: Proposals): string {
  if (!scale) return ''
  if (scale.from === 'dimensions') return `Worked out from ${scale.words}.`
  const from = scale.from === 'units' ? `Found in the file: ${scale.words}.` : `Found on the sheet: ${scale.words}.`
  const { found, agree } = dimensions
  // A warning says itself how many fit.
  if (found === 0 || warnings.length > 0) return from
  if (agree === found) return `${from} ${found === 1 ? 'The written length fits' : `All ${found} written lengths fit`} it.`
  return `${from} ${agree} of ${found} written lengths fit it.`
}

export function pitchWords(faces: FoundFace[]): string {
  const known = faces.filter((f) => f.pitch12 !== null).length
  const open = faces.length - known
  const count = (n: number) => (n === 1 ? '1 face' : `${n} faces`)
  if (known === 0) return 'No pitch was found on the drawing. You set it in a later step.'
  if (open === 0) return 'The drawing gives a pitch for every face. Check them in the Pitch step.'
  return `The drawing gives a pitch for ${count(known)}. ${count(open)} still ${open === 1 ? 'needs' : 'need'} one.`
}
