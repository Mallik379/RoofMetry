import type { Page } from '@playwright/test'
import { clickAt, getProject } from './editor.ts'
import { planDxf, planPdf, png } from './files.ts'
import { expect, test } from './test.ts'

async function upload(page: Page, name: string, buffer: Buffer): Promise<string> {
  await page.goto('/projects/new')
  await page.getByRole('radio', { name: 'Upload a photo or drawing' }).check()
  await page.getByLabel('Name', { exact: true }).fill('Lot 7, new build')
  await page.locator('input[type=file]').setInputFiles({ name, mimeType: 'application/octet-stream', buffer })
  if (!/png$/.test(name)) await expect(page.getByRole('radio', { name: 'Drawing', exact: true })).toBeChecked()
  else await page.getByRole('radio', { name: 'Drawing', exact: true }).check()
  await page.getByRole('button', { name: 'Create project' }).click()
  await page.waitForURL(/projects\/[0-9a-f-]{36}/)
  return /[0-9a-f-]{36}/.exec(page.url())![0]
}

const outlineOf = async (page: Page, id: string) => (await getProject(page, id)).outline
const heading = (page: Page) => page.getByRole('heading', { name: 'We found the roof in your drawing' })
const count = (page: Page, name: string) => page.getByRole('row', { name }).getByRole('cell')

test('the found scale and faces are taken one by one, then all, and give the right roof', async ({ page, account: _ }) => {
  const id = await upload(page, 'plan.pdf', planPdf())
  await expect(heading(page)).toBeVisible()
  const scale = page.getByRole('region', { name: 'Scale found' })
  await expect(scale).toContainText('1/8" = 1\'-0"')
  await expect(scale).toContainText('All 2 written lengths fit it.')
  await expect(count(page, 'Waiting')).toHaveText('4')
  await expect(page.getByText('The drawing gives a pitch for 2 faces. 2 faces still need one.')).toBeVisible()
  // Looking changes nothing.
  expect((await outlineOf(page, id)).sections ?? []).toEqual([])

  await scale.getByRole('button', { name: 'Yes, use it' }).click()
  await expect(page.getByText('The scale is set.')).toBeVisible()
  const found = await (await page.request.get(`${process.env.UI_URL}/api/projects/${id}/proposals`)).json()
  const face = found.faces.find((f: { group: number; pitch12: number }) => f.group === 1 && f.pitch12 === 6)
  const at = face.corners.map((c: string) => found.corners[c])
  const mid = (k: 'x' | 'y') => at.reduce((s: number, p: { x: number; y: number }) => s + p[k], 0) / at.length
  await clickAt(page, mid('x'), mid('y'))
  await expect(count(page, 'Added')).toHaveText('1')
  await expect(page.locator('.viewer, [role=application]').getByText('Added as A, 6/12')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui20-found.png' })
  await clickAt(page, mid('x'), mid('y')) // a second click does not add it twice
  await expect(count(page, 'Added')).toHaveText('1')

  await page.getByRole('button', { name: 'Add the other 3' }).click()
  await expect(count(page, 'Waiting')).toHaveText('0')
  // All three are one step for undo.
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(count(page, 'Waiting')).toHaveText('3')
  await page.getByRole('button', { name: 'Redo' }).click()
  await page.getByRole('button', { name: 'Next, check the drawing' }).click()
  await expect(page.getByRole('heading', { name: 'Draw each roof section' })).toBeVisible()
  await expect.poll(async () => (await outlineOf(page, id)).sections?.length).toBe(4)
  const { outline, result } = await getProject(page, id)
  expect(Object.keys(outline.corners)).toHaveLength(6) // the faces share their corners
  expect(outline.sections.filter((s: { pitch12: number | null }) => s.pitch12 === 6)).toHaveLength(2)
  expect(result.scale.m_per_px * Math.hypot(at[0].x - at[1].x, at[0].y - at[1].y)).toBeGreaterThan(3)
  const plan = result.sections.reduce((s: number, x: { plan_area_m2: number }) => s + x.plan_area_m2, 0)
  expect(plan).toBeGreaterThan(95.5)
  expect(plan).toBeLessThan(96.5)
})

test('with the keyboard: every face has a button, and shapes of the title block stay apart', async ({ page, account: _ }) => {
  const id = await upload(page, 'plan.pdf', planPdf())
  await expect(heading(page)).toBeVisible()
  await page.getByRole('button', { name: 'Show 1 other shape on the sheet' }).click()
  await expect(page.getByRole('button', { name: 'Add face 5' })).toBeVisible()
  await page.getByRole('button', { name: 'Hide 1 other shape on the sheet' }).click()
  await expect(page.getByRole('button', { name: 'Add face 5' })).toHaveCount(0)
  await page.getByRole('button', { name: /^Add face 1/ }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: /^Face 1, added as A/ })).toBeFocused()
  await expect.poll(async () => (await outlineOf(page, id)).sections?.length).toBe(1)
})

test('every proposal can be ignored: two own lengths, and drawing by hand', async ({ page, account: _ }) => {
  const id = await upload(page, 'plan.pdf', planPdf())
  await expect(heading(page)).toBeVisible()
  await page.getByRole('button', { name: 'No, set it myself' }).click()
  await expect(page.getByRole('heading', { name: 'Set the scale' })).toBeVisible()
  await expect(page.locator('.found-face')).toHaveCount(0)
  for (const [to, length] of [[[700, 200], '40'], [[200, 600], '32']] as const) {
    await clickAt(page, 200, 200)
    await clickAt(page, to[0], to[1])
    await page.getByLabel('How long is this line?').fill(length)
    await page.keyboard.press('Enter')
  }
  await page.getByRole('button', { name: 'Next, draw the roof' }).click()
  for (const [x, y] of [[300, 300], [600, 300], [600, 500]] as const) await clickAt(page, x, y)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('button', { name: 'A 3 corners' })).toBeVisible()
  await expect.poll(async () => (await outlineOf(page, id)).sections?.length).toBe(1)
  // Coming back does not push the proposals again, but they can be opened.
  await page.getByRole('button', { name: 'Scale' }).click()
  await expect(page.getByRole('heading', { name: 'Set the scale' })).toBeVisible()
  await page.getByRole('button', { name: 'Show what was found in the drawing' }).click()
  await expect(heading(page)).toBeVisible()
})

test('a scan without lines goes straight to setting the scale', async ({ page, account: _ }) => {
  await upload(page, 'scan.png', png(900, 700, () => [240, 240, 235]))
  await expect(page.getByRole('heading', { name: 'Set the scale' })).toBeVisible()
  await page.waitForLoadState('networkidle')
  await expect(page.getByRole('heading', { name: 'Set the scale' })).toBeVisible()
  await expect(page.getByText('found in')).toHaveCount(0)
  await expect(page.getByText('Click the first end of a line.')).toBeVisible()
})

test('a doubtful scale carries its warning', async ({ page, account: _ }) => {
  await upload(page, 'plan.pdf', planPdf({ printed: 0.5 }))
  const scale = page.getByRole('region', { name: 'Scale found' })
  await expect(scale.getByRole('alert')).toContainText('Only 0 of 2 written dimensions fit this scale.')
  await expect(scale.getByRole('button', { name: 'Use it anyway' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui20-doubt.png' })
})

test('a DXF file is uploaded and brings its scale', async ({ page, account: _ }) => {
  await upload(page, 'plan.dxf', planDxf())
  await expect(page.getByRole('region', { name: 'Scale found' })).toContainText('Found in the file: units: metres.')
  await expect(page.getByRole('button', { name: 'Add all 4 faces' })).toBeVisible()
})

test('a drawing that cannot be read right now says so and does not block anybody', async ({ page, account: _ }) => {
  let asked = 0
  await page.route('**/proposals', (route) =>
    ++asked === 1
      ? route.fulfill({ json: { status: 'failed', code: 'busy', message: 'Other drawings are being read right now.', corners: {}, faces: [], scale: null, dimensions: { found: 0, agree: 0 }, warnings: [] } })
      : route.continue(),
  )
  await upload(page, 'plan.pdf', planPdf())
  await expect(page.getByText('Other drawings are being read right now.')).toBeVisible()
  await expect(page.getByText('Click the first end of a line.')).toBeVisible()
  await page.getByRole('button', { name: 'Try to read it again' }).click()
  await expect(heading(page)).toBeVisible()
})
