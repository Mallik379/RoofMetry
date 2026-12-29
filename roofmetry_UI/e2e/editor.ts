/** Helpers that click on image pixels, whatever the zoom. */
import type { Page } from '@playwright/test'

export async function screenPoint(page: Page, x: number, y: number) {
  const image = await page.getByRole('application').locator('img').first().boundingBox()
  const scale = Number(await page.getByRole('application').getAttribute('data-scale'))
  if (!image) throw new Error('no image')
  return { x: image.x + x * scale, y: image.y + y * scale }
}

export async function clickAt(page: Page, x: number, y: number) {
  const p = await screenPoint(page, x, y)
  await page.mouse.click(p.x, p.y)
}

export async function dragTo(page: Page, from: [number, number], to: [number, number]) {
  const a = await screenPoint(page, ...from)
  const b = await screenPoint(page, ...to)
  await page.mouse.move(a.x, a.y)
  await page.mouse.down()
  await page.mouse.move((a.x + b.x) / 2, (a.y + b.y) / 2, { steps: 3 })
  await page.mouse.move(b.x, b.y, { steps: 3 })
  await page.mouse.up()
}

export async function getProject(page: Page, id: string) {
  const answer = await page.request.get(`${process.env.UI_URL}/api/projects/${id}`)
  return answer.json()
}

/** The gable of the API-5 table, 10 × 8 m at 40 pixels per metre, with two known lengths.
 * Its upper left corner is at 200, 200. */
export const GABLE = {
  references: [
    { id: 'r1', a: { x: 200, y: 200 }, b: { x: 600, y: 200 }, length_m: 10 },
    { id: 'r2', a: { x: 200, y: 200 }, b: { x: 200, y: 520 }, length_m: 8 },
  ],
  corners: {
    c1: { x: 200, y: 200 }, c2: { x: 600, y: 200 }, c3: { x: 600, y: 360 },
    c4: { x: 200, y: 360 }, c5: { x: 600, y: 520 }, c6: { x: 200, y: 520 },
  },
  sections: [
    { id: 's1', label: 'A', corners: ['c1', 'c2', 'c3', 'c4'] },
    { id: 's2', label: 'B', corners: ['c4', 'c3', 'c5', 'c6'] },
  ],
  edge_notes: {},
  waste_pct: 10,
  draft: null,
}

export async function saveOutline(page: Page, id: string, outline: unknown, revision = 0) {
  const answer = await page.request.put(`${process.env.UI_URL}/api/projects/${id}/outline`, {
    data: { revision, outline },
  })
  if (!answer.ok()) throw new Error(await answer.text())
}
