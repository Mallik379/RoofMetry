import { clickAt, dragTo, GABLE, getProject, saveOutline, screenPoint } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const roof = (x: number, y: number): [number, number, number] =>
  x > 200 && x < 600 && y > 200 && y < 520 ? (y < 360 ? [170, 160, 150] : [120, 112, 105]) : [110, 170, 80]
/** The lower right corner of the roof lies in the dark. */
const blacked = png(900, 700, (x, y) => (x > 330 && y > 380 ? [6, 6, 6] : roof(x, y)))
const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
const pitched = { ...GABLE, sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })) }

test('a photo with a blacked-out corner: flagged, decided, and estimated in the totals', async ({
  page, account: _,
}) => {
  await page.goto('/projects/new')
  await page.getByRole('radio', { name: 'Upload a photo or drawing' }).check()
  await page.getByLabel('Name').fill('Dark corner')
  await page.getByLabel('Units').selectOption('m')
  await page.locator('input[type=file]').setInputFiles({ name: 'dark.png', mimeType: 'image/png', buffer: blacked })
  await page.getByRole('button', { name: 'Create project' }).click()
  await page.waitForURL(/projects\/[0-9a-f-]{36}/)
  const id = /projects\/([0-9a-f-]{36})/.exec(page.url())![1]!
  await saveOutline(page, id, pitched)
  await page.goto(`/projects/${id}`)

  await expect(page.getByRole('heading', { name: '2 edges need a decision' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Bottom eave of section B' })).toBeVisible()
  await expect(page.getByText('This edge is in deep shadow.')).toBeVisible()
  await expect(page.getByText('Compare every edge with the photo.')).toBeVisible()
  await expect(page.getByText('Edge 1 of 2')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui7-open.png' })
  await page.getByRole('button', { name: /It is hidden, this is my best estimate/ }).click()
  await expect(page.getByRole('heading', { name: '1 edge needs a decision' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Right rake of section B' })).toBeVisible()
  await page.getByRole('button', { name: /I can see it, the line is right/ }).click()
  await expect(page.getByRole('heading', { name: 'No edge needs a decision' })).toBeVisible()
  await expect(page.getByText('Estimated so far: 10.00 m')).toBeVisible()
  await page.getByRole('button', { name: 'Fit to screen' }).click()
  await expect(page.locator('.label text').filter({ hasText: 'Eave 10.00 m est.' })).toHaveCount(1)
  await expect(page.locator('.save-line')).toHaveText('Saved')
  const { totals } = (await getProject(page, id)).result
  expect(totals.lengths.eave).toMatchObject({ count: 2, length_m: 20, estimated_m: 10 })

  // The decision was about the old position: moving a corner clears it, undo brings it back.
  await dragTo(page, [200, 520], [185, 535])
  await expect(page.getByRole('heading', { name: '1 edge needs a decision' })).toBeVisible()
  await page.keyboard.press('Control+z')
  await expect(page.getByRole('heading', { name: 'No edge needs a decision' })).toBeVisible()
  await expect(page.getByText('Estimated so far: 10.00 m')).toBeVisible()
})

test('all open edges are marked as estimated at once, and the roof can be confirmed', async ({ page, account: _ }) => {
  const dark = png(900, 700, (x, y) => (x > 330 ? [6, 6, 6] : roof(x, y)))
  const id = await makeProject(page.request, dark, { display_units: 'm' })
  await saveOutline(page, id, pitched)
  await page.goto(`/projects/${id}?step=check`)
  const heading = page.getByRole('heading', { name: /edges need a decision/ })
  await expect(heading).toBeVisible()
  const before = Number.parseInt(await heading.innerText())
  expect(before).toBeGreaterThan(3)
  // One is decided by hand: that decision stays.
  await page.getByRole('button', { name: /I can see it, the line is right/ }).click()
  const all = page.getByRole('button', { name: `Mark all ${before - 1} open edges as estimated` })
  await all.scrollIntoViewIfNeeded()
  await page.screenshot({ path: 'test-results/ui7-all.png' })
  await all.focus()
  await page.keyboard.press('Enter')
  const done = page.getByRole('heading', { name: 'No edge needs a decision' })
  await expect(done).toBeFocused()
  await expect(all).toHaveCount(0)

  // One step for undo.
  await page.keyboard.press('Control+z')
  await expect(all).toBeVisible()
  await page.keyboard.press('Control+Shift+z')
  await expect(done).toBeVisible()
  await expect(page.locator('.save-line')).toHaveText('Saved')
  const { outline, result } = await getProject(page, id)
  const reviews = Object.values(outline.edge_notes as Record<string, { review: string }>).map((n) => n.review)
  expect(reviews.filter((r) => r === 'estimated')).toHaveLength(before - 1)
  expect(reviews.filter((r) => r === 'confirmed')).toHaveLength(1)
  expect(result.can_confirm).toBe(true)
  const answer = await page.request.post(`${process.env.UI_URL}/api/projects/${id}/confirm`, {
    data: { revision: (await getProject(page, id)).revision },
  })
  expect(answer.status()).toBe(201)
})

test('the hidden corner goes where two visible edges would meet', async ({ page, account: _ }) => {
  const id = await makeProject(page.request, png(900, 700, roof), { display_units: 'm' })
  // Drawn only as far as the roof is visible: the corner at 600 / 520 is cut off.
  await saveOutline(page, id, {
    ...pitched,
    corners: { ...GABLE.corners, c5: { x: 600, y: 440 }, c7: { x: 480, y: 520 } },
    sections: [
      pitched.sections[0],
      { ...pitched.sections[1], corners: ['c4', 'c3', 'c5', 'c7', 'c6'], low_edge: ['c7', 'c6'] },
    ],
  })
  await page.goto(`/projects/${id}?step=check`)
  const hidden = page.getByRole('button', { name: 'Find the hidden corner' })
  await hidden.click()
  await page.getByRole('button', { name: 'Fit to screen' }).click()
  await clickAt(page, 300, 200)
  await clickAt(page, 300, 520)
  await expect(page.getByRole('alert')).toContainText('almost the same way')
  await expect(page.getByRole('button', { name: 'Place the corner here' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Pick other edges' }).click()
  await clickAt(page, 300, 520)
  await clickAt(page, 600, 400)
  await expect(page.getByText('The corner goes here')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui7-hidden.png' })
  await page.getByRole('button', { name: 'Place the corner here' }).click()
  await expect(page.getByText('Estimated so far: 14.47 m')).toBeVisible()
  const { outline } = await getProject(page, id)
  expect(Object.keys(outline.corners)).toHaveLength(6)
  expect(Object.values(outline.corners)).toContainEqual({ x: 600, y: 520 })

  // Any edge can be marked, also one the check did not list.
  const top = await screenPoint(page, 300, 200)
  await page.mouse.click(top.x, top.y)
  await expect(page.getByRole('heading', { name: 'Top eave of section A' })).toBeVisible()
  await page.getByRole('button', { name: /It is hidden/ }).click()
  await expect(page.getByText('Estimated so far: 24.47 m')).toBeVisible()
})
