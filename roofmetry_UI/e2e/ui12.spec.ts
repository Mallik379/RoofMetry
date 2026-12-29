import type { Page } from '@playwright/test'
import { clickAt, dragTo, GABLE, getProject, saveOutline, screenPoint } from './editor.ts'
import { png } from './files.ts'
import { addressProject, expect, makeProject, prepare, test } from './test.ts'

const saved = (page: Page) => expect(page.locator('.save-line')).toHaveText('Saved')
type Points = Record<string, { x: number; y: number }>

test('from an address to a confirmed measurement; the moved corner stays exactly where it was put', async ({
  page, account: _,
}) => {
  await page.goto('/projects/new')
  await page.getByLabel('Address of the roof').fill('12 E Sample St, Lexington, KY')
  await page.getByRole('button', { name: 'Find' }).click()
  await page.getByRole('button', { name: 'Next, pick the building' }).click()
  await page.getByRole('button', { name: 'Measure this building' }).click()
  await page.waitForURL(/projects\/[0-9a-f-]{36}$/)
  const id = /[0-9a-f-]{36}$/.exec(page.url())![0]
  await prepare(id)

  await expect(page.getByRole('heading', { name: 'Drawn by the app' })).toBeVisible()
  await expect(page.getByText('Check every border against the photo.')).toBeVisible()
  await expect(page.getByText('First estimate, not checked yet')).toBeVisible()
  await expect(page.locator('.big-area')).toHaveText(/^96\d sq ft$/)
  await page.screenshot({ path: 'test-results/ui12-estimate.png' })
  await page.getByRole('button', { name: 'Results' }).click()
  await expect(page.getByText('First estimate, not checked yet')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Confirm measurement' })).toBeDisabled()
  await page.getByRole('button', { name: 'Go to Draw' }).click()

  const { c1 } = (await getProject(page, id)).outline.corners as Points
  await dragTo(page, [c1!.x, c1!.y], [c1!.x - 14, c1!.y - 9])
  await saved(page)
  const put = ((await getProject(page, id)).outline.corners as Points).c1!
  expect(Math.abs(put.x - (c1!.x - 14))).toBeLessThan(1)
  expect(Math.abs(put.y - (c1!.y - 9))).toBeLessThan(1)
  await page.getByRole('button', { name: 'The borders are right' }).click()

  const open = page.getByRole('heading', { name: /needs? a decision$/ })
  await expect(open).toHaveText(/^\d+ edges? needs? a decision$/)
  const done = page.getByRole('heading', { name: 'No edge needs a decision' })
  while (!(await done.isVisible())) {
    const before = await open.innerText()
    await page.getByRole('button', { name: /It is hidden/ }).click()
    await expect(open).not.toHaveText(before)
  }
  await page.getByRole('button', { name: 'Next, see the results' }).click()
  await expect(page.getByText('First estimate, not checked yet')).toHaveCount(0)
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 1 is confirmed')).toBeVisible()
  const final = await getProject(page, id)
  expect(final.status).toBe('confirmed')
  expect(final.outline.draft).toBe('checked')
  expect(final.outline.corners.c1).toEqual(put)
})

test('moving the whole roof, the source of a pitch, different dates, and going back', async ({
  page, account: _,
}) => {
  const id = await addressProject(page.request)
  await prepare(id, { photos: { 2026: 'clear' }, heights: 2025 })
  await page.goto(`/projects/${id}`)
  const dates =
    'The roof heights are from 2025 and the photo is from 2026. Check that the roof was not changed in between.'
  await expect(page.getByText(dates)).toBeVisible()
  const automatic = (await getProject(page, id)).outline
  await page.getByRole('button', { name: 'Move the roof' }).click()
  const grip = page.getByRole('button', { name: /^The whole roof/ })
  await grip.press('Shift+ArrowRight')
  await grip.press('ArrowUp')
  const [a, c] = [automatic.corners.c1, automatic.corners.c3]
  const m = [(a.x + c.x) / 2 + 10, (a.y + c.y) / 2 - 1] as const
  await dragTo(page, [m[0], m[1]], [m[0] + 6, m[1] + 8])
  await saved(page)
  const moved = (await getProject(page, id)).outline.corners as Points
  for (const [key, p] of Object.entries(automatic.corners as Points)) {
    expect(Math.abs(moved[key]!.x - (p.x + 16))).toBeLessThan(1)
    expect(Math.abs(moved[key]!.y - (p.y + 7))).toBeLessThan(1)
  }

  await page.getByRole('button', { name: 'Pitch', exact: true }).click()
  await expect(page.getByText('From roof heights, 2025')).toBeVisible()
  await expect(page.getByText(dates)).toBeVisible()
  await page.getByLabel('Pitch, rise per 12').fill('7')
  await expect(page.getByText('Entered by you')).toBeVisible()
  await saved(page)
  expect((await getProject(page, id)).outline.sections[0]).toMatchObject({ pitch12: 7, pitch_source: 'person' })

  await page.getByRole('button', { name: 'Draw', exact: true }).click()
  await page.getByRole('button', { name: 'Go back to the automatic drawing' }).click()
  const dialog = page.getByRole('dialog', { name: 'Go back to the automatic drawing?' })
  await dialog.getByRole('button', { name: 'Keep my changes' }).click()
  expect((await getProject(page, id)).outline.corners).toEqual(moved)
  await page.getByRole('button', { name: 'Go back to the automatic drawing' }).click()
  await dialog.getByRole('button', { name: 'Replace my changes' }).click()
  await expect(dialog).toBeHidden()
  expect((await getProject(page, id)).outline).toEqual(automatic)
})

test('without heights the building is one section, which can be split', async ({ page, account: _ }) => {
  const id = await addressProject(page.request)
  await prepare(id, { heights: null })
  await page.goto(`/projects/${id}`)
  await expect(page.getByText('The roof heights are not known here')).toBeVisible()
  await expect(page.getByText('Not available yet.')).toBeVisible()
  const { outline } = await getProject(page, id)
  expect(outline.sections).toHaveLength(1)
  const [p, q, r, s] = outline.sections[0].corners.map((c: string) => outline.corners[c])
  const mid = (u: typeof p, v: typeof p) => [(u.x + v.x) / 2, (u.y + v.y) / 2] as const
  // Across the longer way, as a ridge would run.
  const long = Math.hypot(p.x - q.x, p.y - q.y) > Math.hypot(q.x - r.x, q.y - r.y)
  const [from, to] = long ? [mid(q, r), mid(s, p)] : [mid(p, q), mid(r, s)]
  await page.getByRole('button', { name: 'Split a section' }).click()
  await clickAt(page, ...from)
  await expect(page.getByText('Now click the other end of the line.')).toBeVisible()
  await clickAt(page, ...to)
  await expect(page.getByRole('button', { name: 'B 4 corners' })).toBeVisible()
  await saved(page)
  await page.screenshot({ path: 'test-results/ui12-split.png' })
  expect((await getProject(page, id)).result.edges).toHaveLength(7)
})

test('splitting works on an upload too, and a line outside the section is explained', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, () => [110, 140, 80]))
  await saveOutline(page, id, GABLE)
  await page.goto(`/projects/${id}?step=draw`)
  await expect(page.getByRole('heading', { name: 'Draw each roof section' })).toBeVisible()
  await expect(page.getByText('automatic drawing')).toHaveCount(0)
  await page.getByRole('button', { name: 'Split a section' }).click()
  await clickAt(page, 300, 200)
  await clickAt(page, 500, 200)
  await expect(page.getByRole('alert')).toContainText('does not run through the section')
  const hint = await screenPoint(page, 400, 203)
  await page.mouse.move(hint.x, hint.y)
  await clickAt(page, 400, 202)
  await clickAt(page, 400, 358)
  await expect(page.getByRole('button', { name: 'C 4 corners' })).toBeVisible()
})
