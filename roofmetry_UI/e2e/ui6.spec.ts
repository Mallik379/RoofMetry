import { clickAt, GABLE, getProject, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const photo = png(900, 700, (x, y) =>
  x > 200 && x < 600 && y > 200 && y < 520 ? (y < 360 ? [170, 160, 150] : [120, 112, 105]) : [110, 140, 80])

test('completing the gable shows 1 ridge, 2 eaves and 4 rakes with the right lengths', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, photo, { display_units: 'm' })
  await saveOutline(page, id, GABLE)
  await page.goto(`/projects/${id}`)
  await expect(page.getByRole('heading', { name: 'Set pitch and direction' })).toBeVisible()
  await expect(page.getByText('Lengths of sections without a pitch are flat lengths.')).toBeVisible()
  const labels = page.locator('.label text')
  await expect(labels.filter({ hasText: /^10\.00 m$/ })).toHaveCount(3)

  // Section A by clicking, from the pitch to the side.
  const pitch = page.getByLabel('Pitch, rise per 12')
  await expect(pitch).toHaveValue('')
  await pitch.fill('six')
  await expect(page.getByRole('alert')).toContainText('Type the rise per 12')
  await pitch.fill('6')
  await expect(page.getByText('26.6 degrees')).toBeVisible()
  await expect(page.getByText('Click that side of section A on the image.')).toBeVisible()
  await clickAt(page, 300, 202)
  await expect(page.getByLabel('Which edge does water run toward?')).toHaveValue('c1|c2')

  // Section B from the image, with the offer and the keyboard list.
  await page.getByRole('button', { name: 'Use this pitch for all sections without one' }).click()
  await clickAt(page, 300, 480)
  await expect(page.getByRole('heading', { name: 'Section B' })).toBeVisible()
  await expect(pitch).toHaveValue('6')
  await page.getByLabel('Which edge does water run toward?').selectOption({ label: 'The bottom side, 10.00 m' })

  await expect(labels.filter({ hasText: /^Ridge 10\.00 m$/ })).toHaveCount(1)
  await expect(labels.filter({ hasText: /^Eave 10\.00 m$/ })).toHaveCount(2)
  await expect(labels.filter({ hasText: /^Rake 4\.47 m$/ })).toHaveCount(4)
  await expect(page.locator('.arrow')).toHaveCount(2)
  await expect(page.getByText('44.7 m²')).toHaveCount(2)
  await page.screenshot({ path: 'test-results/ui6-pitch.png' })
  await expect(page.locator('.save-line')).toHaveText('Saved')
  const { outline } = await getProject(page, id)
  expect(outline.sections.map((s: { pitch_source: string }) => s.pitch_source)).toEqual(['person', 'person'])
})

test('changing an edge type and going back, and turning the arrow', async ({ page, account: _ }) => {
  const id = await makeProject(page.request, photo, { display_units: 'm' })
  const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
  await saveOutline(page, id, {
    ...GABLE, sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
  })
  await page.goto(`/projects/${id}?step=pitch`)
  const labels = page.locator('.label text')
  await clickAt(page, 300, 361)
  await expect(page.getByLabel('Edge', { exact: true })).toHaveValue('c3|c4')
  const type = page.getByLabel('Type', { exact: true })
  await expect(type.locator('option').first()).toHaveText('Ridge (suggested)')
  await type.selectOption('Pitch break')
  await expect(labels.filter({ hasText: 'Pitch break 10.00 m' })).toHaveCount(1)
  await type.selectOption('Ridge (suggested)')
  await expect(labels.filter({ hasText: 'Ridge 10.00 m' })).toHaveCount(1)

  await page.getByLabel('Which edge does water run toward?').selectOption('None of them, turn the arrow')
  const angle = page.getByLabel('Direction of the arrow in degrees')
  await expect(angle).toHaveValue('0')
  const tip = page.getByRole('button', { name: 'Turn the arrow of section A' })
  const box = (await tip.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  const image = (await page.getByRole('application').locator('img').first().boundingBox())!
  const scale = image.width / 900
  await page.mouse.move(image.x + 520 * scale, image.y + 282 * scale, { steps: 4 })
  await page.mouse.up()
  expect(Number(await angle.inputValue())).toBeGreaterThan(80)
  expect(Number(await angle.inputValue())).toBeLessThan(100)
  await angle.fill('90')
  await expect(page.locator('.save-line')).toHaveText('Saved')
  await expect.poll(async () => (await getProject(page, id)).outline.sections[0])
    .toMatchObject({ low_edge: null, downhill_deg: 90 })
})

