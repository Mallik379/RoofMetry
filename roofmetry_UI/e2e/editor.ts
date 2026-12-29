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
