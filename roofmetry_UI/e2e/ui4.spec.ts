import { clickAt, dragTo, getProject } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const photo = png(1000, 800, (x, y) => (x > 200 && x < 800 && y > 200 && y < 600 ? [150, 140, 130] : [110, 140, 80]))

test('two known lengths: typing, wrong input, what each measures, dragging and undo', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, photo)
  await page.goto(`/projects/${id}`)
  await expect(page.getByRole('heading', { name: 'Set the scale' })).toBeVisible()
  await expect(page.getByText('Choose a level line at roof height, such as an eave.')).toBeVisible()
  await clickAt(page, 200, 200)
  await expect(page.getByText('Now click the other end.')).toBeVisible()
  await clickAt(page, 800, 200)
  const input = page.getByLabel('How long is this line?')
  await expect(input).toBeFocused()
  await input.fill('forty')
  await input.press('Enter')
  await expect(page.getByRole('alert')).toContainText(`feet and inches such as 40' 6"`)
  await input.fill(`60'`)
  await input.press('Enter')
  await expect(page.getByText('You entered 60 ft. It measures 60.0 ft (0.0%).')).toBeVisible()
  await expect(page.getByText('Now add a second length in another direction')).toBeVisible()

  // An end may also lie on something that is drawn already.
  await clickAt(page, 500, 200)
  await expect(page.getByText('Now click the other end.')).toBeVisible()
  await page.keyboard.press('Escape')
  await clickAt(page, 200, 200)
  await clickAt(page, 200, 600)
  await input.fill(`41' 6"`)
  await page.getByRole('button', { name: 'Set', exact: true }).click()
  await expect(page.getByText('You entered 41.5 ft. It measures')).toBeVisible()
  await expect(page.getByLabel('Length 2', { exact: true })).toHaveValue('41.5 ft')
  await expect(page.getByText('The known lengths do not agree')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui4-scale.png' })

  // The length was mistyped: correct it, then drag an end.
  await page.getByLabel('Length 2', { exact: true }).fill('40')
  await page.getByLabel('Length 2', { exact: true }).press('Enter')
  await expect(page.getByText('The lengths agree')).toBeVisible()
  await expect(page.locator('.save-line')).toHaveText('Saved')
  await dragTo(page, [800, 200], [780, 210])
  await expect(page.getByText('You entered 60 ft. It measures 60.0 ft (0.0%).')).toBeHidden()
  await expect.poll(async () => {
    const { outline } = await getProject(page, id)
    return [Math.round(outline.references[0].b.x), Math.round(outline.references[0].b.y)]
  }).toEqual([780, 210])
  await page.keyboard.press('Control+z')
  await expect(page.getByText('You entered 60 ft. It measures 60.0 ft (0.0%).')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Scale' }).click()
  await expect(page.getByLabel('Length 1', { exact: true })).toHaveValue('60 ft')
})

test('a length can be set with the keyboard alone', async ({ page, account: _ }) => {
  const id = await makeProject(page.request, photo, { display_units: 'm' })
  await page.goto(`/projects/${id}`)
  const viewer = page.getByRole('application')
  await viewer.press('ArrowRight')
  await viewer.press('Enter')
  for (let i = 0; i < 8; i++) await viewer.press('Shift+ArrowRight')
  await viewer.press('Enter')
  const input = page.getByLabel('How long is this line?')
  await expect(input).toBeFocused()
  await page.keyboard.type('12.5')
  await page.keyboard.press('Enter')
  await expect(page.getByText('You entered 12.5 m. It measures 12.50 m (0.0%).')).toBeVisible()
  const { outline } = await getProject(page, id)
  expect(outline.references[0].a.y).toBe(outline.references[0].b.y)
  expect(outline.references[0].b.x).toBeGreaterThan(outline.references[0].a.x + 50)
})
