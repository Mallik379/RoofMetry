import { GABLE, getProject, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

test('enter feet and inches, see both numbers, and correct the border that does not fit', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, () => [110, 170, 80]))
  const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
  const keys = ['c1|c2', 'c2|c3', 'c3|c4', 'c1|c4', 'c3|c5', 'c5|c6', 'c4|c6']
  await saveOutline(page, id, {
    ...GABLE,
    sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
    edge_notes: Object.fromEntries(keys.map((k) => [k, { type: null, review: 'confirmed' }])),
  })
  await page.goto(`/projects/${id}?step=results`)
  const panel = page.getByRole('complementary', { name: 'Results' })
  await expect(panel.getByRole('button', { name: /Checked on site/ })).toHaveCount(0) // not before
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  const site = panel.getByRole('region', { name: 'Checked on site' })
  await site.getByRole('button', { name: 'Add a value from the site' }).click()

  const dialog = page.getByRole('dialog', { name: 'Add a value from the site' })
  await expect(dialog.getByLabel('What did you measure?')).toBeFocused()
  await dialog.getByLabel('What did you measure?').selectOption('Top eave of section A')
  await expect(dialog.getByText('In the drawing: 32.8 ft')).toBeVisible()
  await dialog.getByLabel('Value').fill('32 and a half')
  await dialog.getByRole('button', { name: 'Save value' }).click()
  await expect(dialog.getByText(/feet and inches such as 40' 6"/)).toBeVisible()
  await expect(dialog.getByText('Write a few words about how it was measured.')).toBeVisible()
  // The eave is 10 m, which is 32' 10". 32' 6" is less than 2% away.
  await dialog.getByLabel('Value').fill(`32' 6"`)
  await dialog.getByLabel('Note').fill('Tape, measured twice')
  await dialog.getByRole('button', { name: 'Save value' }).click()
  await expect(dialog).toHaveCount(0)
  const row = site.getByRole('row', { name: /Top eave of section A/ })
  await expect(row.getByRole('cell')).toHaveText(['32.8 ft', '32.5 ft', '−4 in'])
  await expect(site.getByText(/Correct this border/)).toHaveCount(0)

  await site.getByRole('button', { name: 'Add a value from the site' }).click()
  await dialog.getByLabel('What did you measure?').selectOption('Top eave of section A')
  await dialog.getByLabel('Value').fill(`34' 0"`)
  await dialog.getByLabel('Note').fill('Tape, a third time')
  await dialog.getByRole('button', { name: 'Save value' }).click()
  await expect(site.getByText('Your site value is 1 ft 2 in longer.')).toBeVisible()
  await expect(row.getByRole('cell')).toHaveText(['32.8 ft', '34.0 ft', '+1 ft 2 in'])
  await expect(panel.getByText('Version 1 is confirmed')).toBeVisible() // the drawing is as it was
  const scale = () => page.getByRole('application').getAttribute('data-scale').then(Number)
  const before = await scale()
  await site.getByRole('button', { name: 'Show this border' }).click()
  await expect.poll(scale).toBeGreaterThan(before)
  await page.screenshot({ path: 'test-results/ui17-check.png' })

  await page.reload()
  await expect(site.getByText('Your site value is 1 ft 2 in longer.')).toBeVisible()

  // Longer by the same amount in the drawing: the question is settled.
  const now = await getProject(page, id)
  const longer = 34 * 0.3048 * 40
  const { c2, c3, c5 } = now.outline.corners
  const corners = { ...now.outline.corners, c2: { ...c2, x: 200 + longer }, c3: { ...c3, x: 200 + longer }, c5: { ...c5, x: 200 + longer } }
  await saveOutline(page, id, { ...now.outline, corners }, now.revision)
  await page.reload()
  await expect(row.getByRole('cell')).toHaveText(['34.0 ft', '34.0 ft', 'Same'])
  await expect(site.getByText(/Correct this border/)).toHaveCount(0)
  await expect(site.getByText('You can add values once the roof is confirmed.')).toBeVisible()
})

test('each number in the results opens the form with itself chosen', async ({ page, account: _ }) => {
  const id = await makeProject(page.request, png(900, 700, () => [110, 170, 80]))
  const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
  const keys = ['c1|c2', 'c2|c3', 'c3|c4', 'c1|c4', 'c3|c5', 'c5|c6', 'c4|c6']
  await saveOutline(page, id, {
    ...GABLE,
    sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
    edge_notes: Object.fromEntries(keys.map((k) => [k, { type: null, review: 'confirmed' }])),
  })
  await page.goto(`/projects/${id}?step=results`)
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  const dialog = page.getByRole('dialog')
  await page.getByRole('button', { name: 'Checked on site: rake' }).click()
  await expect(dialog.getByLabel('What did you measure?')).toHaveValue('total:rake')
  await expect(dialog.getByLabel('Value')).toBeFocused()
  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Checked on site: roof area' }).click()
  await dialog.getByLabel('Value').fill('10')
  await dialog.getByLabel('Unit').selectOption('squares')
  await dialog.getByLabel('Note').fill('From the old roof plan')
  await dialog.getByRole('button', { name: 'Save value' }).click()
  const row = page.getByRole('row', { name: /^Roof area/ })
  await expect(row.getByRole('cell')).toHaveText(['963 sq ft', '1,000 sq ft', '+37 sq ft'])
  // A pitch, and a unit that does not fit it is not offered.
  await page.getByRole('button', { name: 'Add a value from the site' }).click()
  await dialog.getByLabel('What did you measure?').selectOption('Pitch of section B')
  await expect(dialog.getByLabel('Unit').getByRole('option')).toHaveText(['rise per 12'])
  await dialog.getByLabel('Value').fill('6/12')
  await dialog.getByLabel('Note').fill('Pitch gauge')
  await dialog.getByRole('button', { name: 'Save value' }).click()
  await expect(page.getByRole('row', { name: /^Pitch of section B/ }).getByRole('cell')).toHaveText(['6/12', '6/12', 'Same'])
})
