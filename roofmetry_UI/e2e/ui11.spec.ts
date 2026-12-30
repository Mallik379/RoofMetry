import type { Page } from '@playwright/test'
import { dragTo, getProject, saveOutline } from './editor.ts'
import { addressProject, expect, prepare, test } from './test.ts'

const shownPhoto = (page: Page) =>
  page.getByRole('application').locator('img').first().evaluate((e: HTMLImageElement) =>
    new URL(e.src).searchParams.get('image_id'))

test('looking at a second photo, going back, then using it leaves the corners alone', async ({
  page, account: _,
}) => {
  const id = await addressProject(page.request)
  await prepare(id, { photos: { 2025: 'clear', 2023: 'half_black' } })
  await page.goto(`/projects/${id}?step=draw`)
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await page.getByRole('button', { name: 'Select and correct' }).click()
  const { c1 } = (await getProject(page, id)).outline.corners
  await dragTo(page, [c1.x, c1.y], [c1.x - 20, c1.y - 12])
  await expect(page.locator('.save-line')).toHaveText('Saved')
  const mine = await getProject(page, id)
  const [edge] = mine.result.edges
  mine.outline.edge_notes = { [edge.key]: { type: null, review: 'estimated' } }
  await saveOutline(page, id, mine.outline, mine.revision)
  const before = await getProject(page, id)

  await page.goto(`/projects/${id}?step=photo`)
  await expect(page.getByRole('heading', { name: 'This photo shows the borders best' })).toBeVisible()
  await expect(page.getByText('Picked because 100% of the roof border is visible')).toBeVisible()
  await expect(page.getByText('Borders in deep shadow')).toBeVisible()
  await expect(page.getByText('The scale comes from the map')).toContainText('One pixel is 8 cm (3 in) on the roof.')
  await expect(page.getByRole('link', { name: 'Open in Google Maps' })).toBeVisible()
  await expect(page.getByText(/accura/i)).toHaveCount(0)
  await page.screenshot({ path: 'test-results/ui11-photo.png' })

  // Looking changes nothing, and the view stays where it is.
  const viewer = page.getByRole('application')
  await page.getByRole('button', { name: 'Zoom in' }).click()
  await viewer.press('ArrowRight')
  const place = () => viewer.locator('img').first().evaluate((e) => e.style.transform)
  const [view, first] = [await place(), await shownPhoto(page)]
  await page.getByText('March 2023').click()
  await expect(page.getByRole('heading', { name: 'Looking at March 2023' })).toBeVisible()
  expect(await shownPhoto(page)).not.toBe(first)
  expect(await place()).toBe(view)
  await page.getByRole('button', { name: 'Back to the photo in use' }).click()
  expect(await shownPhoto(page)).toBe(first)
  expect(await getProject(page, id)).toEqual(before)

  await page.getByText('March 2023').click()
  await page.getByRole('button', { name: 'Use this photo' }).click()
  const dialog = page.getByRole('dialog', { name: 'Use this photo?' })
  await expect(dialog).toContainText('Those decisions are cleared')
  await dialog.getByRole('button', { name: 'Keep the photo in use' }).click()
  expect((await getProject(page, id)).revision).toBe(before.revision)
  await page.getByRole('button', { name: 'Use this photo' }).click()
  await dialog.getByRole('button', { name: 'Use this photo' }).click()
  await expect(page.getByRole('heading', { name: 'The photo in use' })).toBeVisible()
  expect(await place()).toBe(view)
  const after = await getProject(page, id)
  expect(after.outline.corners).toEqual(before.outline.corners)
  expect(after.outline.edge_notes).toEqual({})
  expect(after.images.find((i: { selected: boolean }) => i.selected).captured_to).toBe('2023-03-01')

  // The new photo stays in the other steps, and drawing goes on from there.
  await page.getByRole('button', { name: 'Next, check the drawing' }).click()
  expect(await shownPhoto(page)).not.toBe(first)
  await page.getByRole('button', { name: 'Fit to screen' }).click()
  const c = after.outline.corners.c1
  await dragTo(page, [c.x, c.y], [c.x + 5, c.y + 5])
  await expect.poll(async () => (await getProject(page, id)).revision).toBeGreaterThan(after.revision)
  await expect(page.locator('.save-line')).toHaveText('Saved')
})

test('without a good photo the best one is shown, measured, and its quality told', async ({
  page, account: _,
}) => {
  const id = await addressProject(page.request)
  await prepare(id, { photos: { 2015: 'clear', 2014: 'half_black' } })
  await page.goto(`/projects/${id}?step=photo`)
  await expect(page.getByRole('heading', { name: 'No good photo was found' })).toBeVisible()
  const quality = page.getByRole('status', { name: 'Photo quality' })
  await expect(quality).toContainText('Photo quality: poor')
  await expect(quality).toContainText('An old photo')
  await expect(page.getByRole('link', { name: 'Upload your own photo or drawing' })).toBeVisible()
  await expect(page.getByText('In use')).toHaveCount(1)
  await page.screenshot({ path: 'test-results/ui11-none.png' })

  // The roof is drawn and measured. Moving its corners checks the photo again.
  await page.getByRole('button', { name: 'Next, check the drawing' }).click()
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await expect(page.getByText('First estimate, not checked yet')).toBeVisible()
  await expect(quality).toContainText('100% of the drawn border')
  await page.screenshot({ path: 'test-results/ui11-poor-draw.png' })
  const before = await getProject(page, id)
  await page.getByRole('button', { name: 'Fit to screen' }).click()
  const c = before.outline.corners.c1
  await dragTo(page, [c.x, c.y], [c.x + 60, c.y + 60])
  await expect.poll(async () => (await getProject(page, id)).revision).toBeGreaterThan(before.revision)
  await expect(quality).not.toContainText('100% of the drawn border')
  const after = await getProject(page, id)
  expect(after.result.photo_quality.score).toBeLessThan(before.result.photo_quality.score)
  expect(after.images.map((x: { id: string }) => x.id)).toEqual(before.images.map((x: { id: string }) => x.id))
  await page.getByRole('button', { name: 'Undo' }).click()
  await expect(quality).toContainText('100% of the drawn border')
})

test('the scale from the map can be checked with a known length', async ({ page, account: _ }) => {
  const id = await addressProject(page.request)
  await prepare(id)
  await page.goto(`/projects/${id}?step=photo`)
  await page.getByRole('button', { name: 'Check the scale with a length you know' }).click()
  await expect(page.getByRole('heading', { name: 'Check the scale' })).toBeVisible()
  await expect(page.getByText('Now add a second length')).toHaveCount(0)
  await page.getByRole('button', { name: 'Back to the photo' }).click()
  await expect(page.getByRole('heading', { name: 'This photo shows the borders best' })).toBeVisible()
})

test('a rough national photo is offered with a warning, and better ones can replace it', async ({
  page, account: _,
}) => {
  const id = await addressProject(page.request)
  await prepare(id, { photos_down: true, rough: true })
  await page.goto(`/projects/${id}?step=photo`)
  await expect(page.getByRole('heading', { name: 'Only a rough photo was found' })).toBeVisible()
  await expect(page.getByText('Date not known')).toBeVisible()
  await expect(page.getByText('Good for a rough estimate only.')).toBeVisible()
  await expect(page.getByText('One pixel is 60 cm (24 in) on the roof.')).toBeVisible()
  await expect(page.getByText('Only a rough national photo is here.')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui11-rough.png' })

  // Still down: the rough photo is there again. Then a person changes the drawing.
  await page.getByRole('button', { name: 'Look for better photos again' }).click()
  await expect(page.getByText('waiting for its turn')).toBeVisible()
  await prepare(id, { photos_down: true, rough: true })
  await expect(page.getByRole('button', { name: 'Look for better photos again' })).toBeVisible()
  await page.getByRole('button', { name: 'Results' }).click()
  await page.getByLabel('Waste allowance').fill('12')
  await expect(page.locator('.save-line')).toHaveText('Saved')
  await expect.poll(async () => (await getProject(page, id)).revision).toBe(2)
  await page.getByRole('button', { name: 'Photo', exact: true }).click()
  await expect(page.getByText('Good for a rough estimate only.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Look for better photos again' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Results' }).click()
  await expect(page.getByText(/One pixel of the original photo is 60 cm/)).toBeVisible()
})

test('without a better photo the rough one is offered, without a useless "look again"', async ({
  page, account: _,
}) => {
  const id = await addressProject(page.request)
  await prepare(id, { photos: {}, rough: true })
  await page.goto(`/projects/${id}?step=photo`)
  await expect(page.getByRole('heading', { name: 'Only a rough photo was found' })).toBeVisible()
  await expect(page.getByText('There is no detailed aerial photo of this place.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Look for better photos again' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Upload your own photo or drawing' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui11-last.png' })
  await page.getByRole('button', { name: 'Next, check the drawing' }).click()
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
})
