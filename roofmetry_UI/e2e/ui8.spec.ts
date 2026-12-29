import type { Page } from '@playwright/test'
import { clickAt, GABLE, getProject, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const roof = (x: number, y: number): [number, number, number] =>
  x > 200 && x < 600 && y > 200 && y < 520 ? (y < 360 ? [170, 160, 150] : [120, 112, 105]) : [110, 170, 80]
const saved = (page: Page) => expect(page.locator('.save-line')).toHaveText('Saved')
/** 10 × 8 m under a 6/12 roof. */
const KNOWN_M2 = 80 * Math.sqrt(1.25)

test('the whole way: upload, lengths, drawing, pitch, hidden edges, confirm', async ({
  page, account: _,
}) => {
  // Upload a photo whose lower right corner lies in the dark.
  await page.goto('/projects/new')
  await page.getByRole('radio', { name: 'Upload a photo or drawing' }).check()
  await page.getByLabel('Name').fill('Whole way')
  await page.getByLabel('Units').selectOption('m')
  await page.locator('input[type=file]').setInputFiles({
    name: 'roof.png', mimeType: 'image/png',
    buffer: png(900, 700, (x, y) => (x > 330 && y > 380 ? [6, 6, 6] : roof(x, y))),
  })
  await page.getByRole('button', { name: 'Create project' }).click()

  // Two known lengths, clicked by hand and so up to a pixel off.
  await expect(page.getByRole('heading', { name: 'Set the scale' })).toBeVisible()
  const input = page.getByLabel('How long is this line?')
  await clickAt(page, 200, 200)
  await clickAt(page, 600, 200)
  await input.fill('10')
  await input.press('Enter')
  await clickAt(page, 200, 201)
  await clickAt(page, 200, 520)
  await input.fill('8')
  await input.press('Enter')
  await expect(page.getByText('The lengths agree')).toBeVisible()

  await page.getByRole('button', { name: 'Draw', exact: true }).click()
  for (const [x, y] of [[200, 200], [600, 200], [600, 360], [200, 360]] as const) await clickAt(page, x, y)
  await page.keyboard.press('Enter')
  for (const [x, y] of [[200, 360], [600, 360], [600, 520], [200, 520]] as const) await clickAt(page, x, y)
  await page.keyboard.press('Enter')

  // Before the pitch there is no area: it says why, and never shows 0.
  await page.getByRole('button', { name: 'Results' }).click()
  await expect(page.getByText('Not available yet').first()).toBeVisible()
  await expect(page.getByText('Sections A, B have no pitch yet.').first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Confirm measurement' })).toBeDisabled()
  await expect(page.getByRole('heading', { name: 'Left to do' })).toBeVisible()
  await page.getByRole('button', { name: 'Go to Pitch' }).first().click()

  await page.getByLabel('Pitch, rise per 12').fill('6')
  await clickAt(page, 300, 201)
  await page.getByRole('button', { name: 'Use this pitch for all sections without one' }).click()
  await clickAt(page, 260, 480)
  await page.getByLabel('Which edge does water run toward?').selectOption({ index: 3 })
  await page.getByRole('button', { name: 'Next, check the edges' }).click()
  await expect(page.getByRole('heading', { name: '2 edges need a decision' })).toBeVisible()
  await page.getByRole('button', { name: /It is hidden/ }).click()
  await expect(page.getByRole('heading', { name: '1 edge needs a decision' })).toBeVisible()
  await page.getByRole('button', { name: /I can see it/ }).click()
  await page.getByRole('button', { name: 'Next, see the results' }).click()
  await page.getByRole('button', { name: 'Fit to screen' }).click()
  await expect(page.getByText('Confirming saves version 1.')).toBeVisible()
  await expect(page.getByText('1 edge is estimated')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui8-results.png' })
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 1 is confirmed')).toBeVisible()

  const id = /projects\/([0-9a-f-]{36})/.exec(page.url())![1]!
  const project = await getProject(page, id)
  expect(project.status).toBe('confirmed')
  const area: number = project.result.totals.area_m2
  expect(Math.abs(area / KNOWN_M2 - 1)).toBeLessThan(0.01)
  await expect(page.locator('.big-area')).toHaveText(`${area.toFixed(1)} m²`)
})

const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
const READY = {
  ...GABLE,
  sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
  edge_notes: { 'c5|c6': { type: null, review: 'estimated' } },
}

test('numbers, waste, a new draft after confirming, history and the print view', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, roof), { address: '18 Alder Lane' })
  await saveOutline(page, id, READY)
  await page.goto(`/projects/${id}`)
  await expect(page.locator('.big-area')).toHaveText('963 sq ft')
  await expect(page.getByText('861 sq ft')).toBeVisible()
  await expect(page.getByText('9.6 squares')).toBeVisible()
  await expect(page.getByText('1,059 sq ft')).toBeVisible()
  await expect(page.getByRole('row', { name: /Eave 65\.6 ft 32\.8 ft of it estimated/ })).toBeVisible()
  await expect(page.getByRole('row', { name: /6\/12 963 sq ft/ })).toBeVisible()

  await page.getByLabel('Waste allowance').fill('150')
  await expect(page.getByRole('alert')).toHaveText('Type a number from 0 to 100.')
  await page.getByLabel('Waste allowance').fill('20')
  await expect(page.getByText('With 20% waste')).toBeVisible()
  await expect(page.getByText('1,155 sq ft')).toBeVisible()
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 1 is confirmed')).toBeVisible()
  await expect(page.getByText('Any change starts a new draft.')).toBeVisible()

  await page.getByRole('button', { name: 'Edit the roof' }).click()
  await expect(page.getByRole('heading', { name: 'Draw each roof section' })).toBeVisible()
  await page.getByRole('button', { name: 'Pitch', exact: true }).click()
  for (const section of ['A', 'B']) {
    await page.getByRole('button', { name: new RegExp(`^${section} 6/12`) }).click()
    await page.getByRole('button', { name: 'Pitch 8', exact: true }).click()
  }
  await saved(page)
  await page.getByRole('button', { name: 'Results' }).click()
  await expect(page.getByText('so this is a new draft. Version 1 stays as it was.')).toBeVisible()
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 2 is confirmed')).toBeVisible()
  const history = page.getByRole('region', { name: 'History' }).getByRole('listitem')
  await expect(history).toHaveCount(2)
  await expect(history.nth(0)).toContainText('Version 2 (latest)')
  await expect(history.nth(1)).toContainText('963 sq ft')
  await page.screenshot({ path: 'test-results/ui8-confirmed.png' })

  await page.getByRole('button', { name: 'Print view' }).click()
  await expect(page.getByRole('heading', { name: 'Miller house' })).toBeVisible()
  await expect(page.getByText('Roof measurement, version 2')).toBeVisible()
  await expect(page.getByText('18 Alder Lane')).toBeVisible()
  await expect(page.getByRole('img', { name: 'Diagram of the roof' }).getByText('32.8 ft est.')).toBeVisible()
  await expect(page.getByText('Double lines marked “est.”')).toBeVisible()
  await page.emulateMedia({ media: 'print' })
  await expect(page.getByRole('button', { name: 'Print' })).toBeHidden()
  await page.setViewportSize({ width: 740, height: 980 })
  await page.screenshot({ path: 'test-results/ui8-print.png' })
})

test('an open item zooms to its place, and a project without a drawing shows no zeros', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, roof))
  await page.goto(`/projects/${id}?step=results`)
  await expect(page.getByText('Nothing is drawn yet.').first()).toBeVisible()
  await expect(page.locator('.big-area')).toHaveCount(0)
  await saveOutline(page, id, {
    ...READY, sections: [READY.sections[0], { ...READY.sections[1], pitch12: null }],
  })
  await page.reload()
  const viewer = page.getByRole('application')
  const before = Number(await viewer.getAttribute('data-scale'))
  await page.getByRole('button', { name: 'Section B has no pitch. Enter its pitch.' }).click()
  await expect.poll(async () => Number(await viewer.getAttribute('data-scale'))).toBeGreaterThan(before)
  await expect(page.locator('.section.selected')).toHaveCount(1)
})
