import type { Page } from '@playwright/test'
import { clickAt, dragTo, getProject, screenPoint } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const photo = png(900, 700, (x, y) =>
  x > 200 && x < 600 && y > 200 && y < 520 ? (y < 360 ? [170, 160, 150] : [120, 112, 105]) : [110, 140, 80])
const saved = (page: Page) => expect(page.locator('.save-line')).toHaveText('Saved')

async function open(page: Page) {
  const id = await makeProject(page.request, photo)
  await page.goto(`/projects/${id}?step=draw`)
  await expect(page.getByRole('heading', { name: 'Draw each roof section' })).toBeVisible()
  await expect(page.getByRole('application')).not.toHaveAttribute('data-scale', '1')
  return id
}

/** The gable of the API-5 table: 10 × 8 m at 40 pixels per metre. */
async function drawGable(page: Page) {
  for (const [x, y] of [[200, 200], [600, 200], [600, 360], [200, 360], [200, 200]] as const) {
    await clickAt(page, x, y)
  }
  // The second section is clicked up to 5 pixels beside the corners of the first.
  for (const [x, y] of [[204, 363], [597, 356], [600, 520], [200, 520]] as const) {
    await clickAt(page, x, y)
  }
  await page.keyboard.press('Enter')
}

test('a gable drawn as two sections has one ridge, not two outer edges', async ({
  page, account: _, baseURL,
}) => {
  const id = await open(page)
  await drawGable(page)
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'B 4 corners' })).toBeVisible()
  await saved(page)
  await page.screenshot({ path: 'test-results/ui5-gable.png' })
  const { outline, revision, result } = await getProject(page, id)
  expect(Object.keys(outline.corners)).toHaveLength(6)
  expect(result.edges).toHaveLength(7)
  expect(result.edges.filter((e: { sections: string[] }) => e.sections.length === 2)).toHaveLength(1)

  // The pitch comes with UI-6; set over the API, the server names the edges.
  const low = { A: ['c1', 'c2'], B: ['c5', 'c6'] } as Record<string, string[]>
  for (const s of outline.sections) Object.assign(s, { pitch12: 6, low_edge: low[s.label] })
  outline.references = [{ id: 'r1', a: { x: 200, y: 200 }, b: { x: 600, y: 200 }, length_m: 10 }]
  const answer = await page.request.put(`${baseURL}/api/projects/${id}/outline`, { data: { revision, outline } })
  const { lengths } = (await answer.json()).result.totals
  expect(lengths.ridge).toMatchObject({ count: 1, length_m: 10 })
  expect(lengths.eave.count).toBe(2)
  expect(lengths.rake.count).toBe(4)
})

test('correcting: hints, dragging, joining, adding, deleting, keys and undo', async ({
  page, account: _,
}) => {
  const id = await open(page)
  const corners = async () => (await getProject(page, id)).outline.corners
  await clickAt(page, 200, 200)
  await clickAt(page, 600, 200)
  await clickAt(page, 605, 366)
  await page.keyboard.press('Backspace')
  await expect(page.getByText('2 corners')).toBeVisible()
  // Shift: a right angle to the side before.
  await page.keyboard.down('Shift')
  await clickAt(page, 607, 360)
  await page.keyboard.up('Shift')
  await clickAt(page, 200, 360)
  const first = await screenPoint(page, 203, 203)
  await page.mouse.move(first.x, first.y)
  await expect(page.getByText('Closes the section')).toBeVisible()
  await expect(page.getByText('4× magnifier')).toBeVisible()
  await page.mouse.click(first.x, first.y)
  await saved(page)
  expect((await corners()).c3.x).toBeCloseTo(600, 0)

  // What a click would join is said before the click; Alt turns it off.
  const side = await screenPoint(page, 300, 364)
  await page.mouse.move(side.x, side.y)
  await expect(page.getByText('Joins this side')).toBeVisible()
  await page.keyboard.down('Alt')
  await page.mouse.move(side.x + 1, side.y)
  await expect(page.getByText('Joins this side')).toBeHidden()
  await page.keyboard.up('Alt')
  const corner = await screenPoint(page, 203, 357)
  await page.mouse.move(corner.x, corner.y)
  await expect(page.getByText('Joins this corner')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui5-snap.png' })
  // The last click was on a drawn dot; the keys still belong to the image.
  await expect(page.getByRole('application')).toBeFocused()

  await page.getByRole('button', { name: 'Select and correct' }).click()
  await dragTo(page, [600, 200], [640, 180])
  await expect.poll(async () => Math.round((await corners()).c2.x)).toBe(640)
  await page.getByRole('button', { name: 'Corner 2', exact: true }).press('Shift+ArrowLeft')
  await page.keyboard.press('ArrowUp')
  await expect.poll(async () => Math.round((await corners()).c2.x)).toBe(630)
  expect(Math.round((await corners()).c2.y)).toBe(179)

  const top = await screenPoint(page, 415, 189.5)
  await page.mouse.dblclick(top.x, top.y)
  await expect(page.getByRole('button', { name: 'A 5 corners' })).toBeVisible()
  await page.keyboard.press('Delete')
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await dragTo(page, [630, 179], [600, 357])
  await expect(page.getByRole('button', { name: 'A 3 corners' })).toBeVisible()
  await page.keyboard.press('Control+z')
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await page.keyboard.press('Control+Shift+z')
  await expect(page.getByRole('button', { name: 'A 3 corners' })).toBeVisible()
  await clickAt(page, 300, 330)
  await page.keyboard.press('Delete')
  await expect(page.getByText('Nothing is drawn yet.')).toBeVisible()
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(page.getByRole('button', { name: 'A 3 corners' })).toBeVisible()
})

test('a section can be drawn with the keyboard alone', async ({ page, account: _ }) => {
  const id = await open(page)
  const viewer = page.getByRole('application')
  await viewer.press('ArrowDown')
  for (const key of ['ArrowRight', 'ArrowDown', 'ArrowLeft']) {
    await viewer.press('Enter')
    for (let i = 0; i < 4; i++) await viewer.press(`Shift+${key}`)
  }
  await viewer.press('Enter')
  await viewer.press('Enter')
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await saved(page)
  expect((await getProject(page, id)).outline.sections[0].corners).toHaveLength(4)
})

test('a failed save says so, keeps the change, warns before closing and tries again', async ({
  page, account: _,
}) => {
  const id = await open(page)
  await page.route('**/outline', (route) => route.abort())
  await drawGable(page)
  await expect(page.locator('.save-line')).toHaveText('Not saved, trying again')
  const asked = page.waitForEvent('dialog')
  const closing = page.close({ runBeforeUnload: true })
  const question = await asked
  expect(question.type()).toBe('beforeunload')
  await question.dismiss()
  await closing
  await page.unroute('**/outline')
  await expect(page.locator('.save-line')).toHaveText('Saved', { timeout: 10_000 })
  expect((await getProject(page, id)).outline.sections).toHaveLength(2)
})

test('changed in another tab: says so and loads that version', async ({ page, account: _, baseURL }) => {
  const id = await open(page)
  await drawGable(page)
  await saved(page)
  const { outline, revision } = await getProject(page, id)
  outline.sections.pop()
  delete outline.corners.c5
  delete outline.corners.c6
  await page.request.put(`${baseURL}/api/projects/${id}/outline`, { data: { revision, outline } })
  await page.getByRole('button', { name: 'Select and correct' }).click()
  await dragTo(page, [600, 200], [640, 180])
  const dialog = page.getByRole('dialog', { name: 'This project changed in another tab' })
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Load the newer version' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'B 4 corners' })).toBeHidden()
  await dragTo(page, [600, 200], [640, 180])
  await expect.poll(async () => Math.round((await getProject(page, id)).outline.corners.c2.x)).toBe(640)
})

test('UI-9: signed out in a second tab, the change made here is saved after signing in again', async ({
  page, context, account,
}) => {
  const id = await open(page)
  await drawGable(page)
  await saved(page)
  const second = await context.newPage()
  await second.goto('/projects')
  await second.getByRole('button', { name: 'Sign out' }).click()
  await expect(second.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.bringToFront()
  await page.getByRole('button', { name: 'Select and correct' }).click()
  await dragTo(page, [600, 200], [650, 190])
  const dialog = page.getByRole('dialog', { name: 'Please sign in again' })
  await dialog.getByLabel('Password').fill(account.password)
  await dialog.getByRole('button', { name: 'Sign in and save' }).click()
  await expect(dialog).toBeHidden()
  await saved(page)
  const { corners } = (await getProject(page, id)).outline
  expect([Math.round(corners.c2.x), Math.round(corners.c2.y)]).toEqual([650, 190])
})
