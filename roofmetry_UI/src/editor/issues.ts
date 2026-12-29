/** What is left to do, in words a person understands. Plain functions, no React. */
import type { Point } from '../viewer/view.ts'
import type { StepId } from './context.ts'
import { WHY } from './hidden.ts'
import { edgesOf, pointsOf } from './outline.ts'
import { nameOfEdge } from './slopes.ts'
import type { Issue, Outline, Result } from './types.ts'

const STEP_OF: Record<string, StepId> = {
  no_scale: 'scale',
  one_reference: 'scale',
  references_same_direction: 'scale',
  references_disagree: 'scale',
  coarse_image: 'scale',
  no_sections: 'draw',
  bad_shape: 'draw',
  overlap: 'draw',
  crowded_edge: 'draw',
  near_corners: 'draw',
  no_pitch: 'pitch',
  steep_pitch: 'pitch',
  no_low_edge: 'pitch',
  planes_disagree: 'pitch',
  unclear_edge: 'check',
  draft_unchecked: 'draw',
  building_not_aligned: 'draw',
  photo_newer_than_heights: 'pitch',
  heights_newer_than_photo: 'pitch',
}

/** The photo and the roof heights are from different times. */
export const DATE_ISSUES = ['photo_newer_than_heights', 'heights_newer_than_photo']

/** The step where the item can be settled. */
export const stepOf = (issue: Issue): StepId | null => STEP_OF[issue.code] ?? null

/** The server names edges and corners by their ids; people know them by their place. */
export function textOf(issue: Issue, outline: Outline, result: Result | null): string {
  const edge = edgesOf(outline).find((e) => e.key === issue.edge_key)
  const found = result?.edges.find((e) => e.key === issue.edge_key)
  if (issue.code === 'unclear_edge') {
    const name = edge ? nameOfEdge(outline, edge, found?.type ?? null) : 'An edge'
    return `${name}: ${found?.unclear ? WHY[found.unclear] : 'It needs a decision.'}`
  }
  const [first, second] = issue.message.match(/\d{4}/g) ?? []
  if (DATE_ISSUES.includes(issue.code) && first && second) {
    const photoFirst = issue.code === 'photo_newer_than_heights'
    const [photo, heights] = photoFirst ? [first, second] : [second, first]
    if (photo === heights) {
      const [later, earlier] = photoFirst ? ['photo is', 'roof heights'] : ['roof heights are', 'photo']
      return `The ${later} from later in ${photo} than the ${earlier}. Check that the roof was not changed in between.`
    }
    return `The roof heights are from ${heights} and the photo is from ${photo}. Check that the roof was not changed in between.`
  }
  return issue.message
    .replace(/the edge \S+\|[^\s.]+/, 'one edge')
    .replace(/along edge \S+\|[^\s.]+/, 'along their shared edge')
    .replace(/\bc(\d+)\b/g, '$1')
}

/** The place on the image that an item is about. */
export function placeOfIssue(issue: Issue, outline: Outline): Point[] {
  if (issue.edge_key) return issue.edge_key.split('|').flatMap((id) => outline.corners[id] ?? [])
  const section = outline.sections.find((s) => s.id === issue.section_id)
  return section ? pointsOf(outline, section) : []
}

/** Why a number is missing. Null when it is there. */
export function whyMissing(
  value: number | null | undefined, needsPitch: boolean, outline: Outline, result: Result | null,
): string | null {
  if (value !== null && value !== undefined) return null
  if (outline.sections.length === 0) return 'Nothing is drawn yet.'
  if (!result || result.scale.m_per_px === null) return 'The image has no scale yet.'
  const names = (ids: string[]) => {
    const few = ids.length === 1
    return { who: `Section${few ? '' : 's'} ${ids.join(', ')}`, has: few ? 'has' : 'have' }
  }
  const bad = result.sections.filter((s) => s.plan_area_m2 === null).map((s) => s.label)
  if (bad.length > 0) return `${names(bad).who} ${names(bad).has} a shape that cannot be measured.`
  const flat = outline.sections.filter((s) => s.pitch12 === null).map((s) => s.label)
  if (needsPitch && flat.length > 0) return `${names(flat).who} ${names(flat).has} no pitch yet.`
  return 'It is being calculated.'
}

/** Reads the waste allowance: 0 to 100 percent. */
export function readWaste(text: string): number | null {
  const typed = text.trim().replace(',', '.').replace(/\s*%$/, '')
  if (!/^\d+(\.\d+)?$/.test(typed)) return null
  const value = Number(typed)
  return value <= 100 ? value : null
}
