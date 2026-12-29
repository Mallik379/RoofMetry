import type { Page } from '@playwright/test'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const TARGET = { x: 803, y: 597 }
const photo = png(1600, 1200, (x, y) =>
  x === TARGET.x && y === TARGET.y ? [255, 0, 0] : x < 800 ? [12, 14, 12] : [120, 125, 120],
)

/** Finds the red pixel in a picture of the screen, without asking the app where it is. */
async function findRed(page: Page) {
  const image = page.getByRole('application').locator('img').first()
  await expect.poll(() => image.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBe(1600)
  let found = { x: NaN, y: NaN, n: 0 }
  await expect.poll(async () => (found = await lookForRed(page)).n).toBeGreaterThan(0)
  return found
}

async function lookForRed(page: Page) {
  const shot = (await page.screenshot()).toString('base64')
  return page.evaluate(async (b64) => {
    const bitmap = await createImageBitmap(await (await fetch(`data:image/png;base64,${b64}`)).blob())
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height)
    const context = canvas.getContext('2d')!
    context.drawImage(bitmap, 0, 0)
    const { data } = context.getImageData(0, 0, bitmap.width, bitmap.height)
    let [x, y, n] = [0, 0, 0]
    for (let i = 0; i < data.length; i += 4) {
      if (data[i]! < 200 || data[i + 1]! > 60 || data[i + 2]! > 60) continue
      x += (i / 4) % bitmap.width
      y += Math.floor(i / 4 / bitmap.width)
      n++
    }
    return { x: x / n + 0.5, y: y / n + 0.5, n }
  }, shot)
}

test('a click on a known image pixel gives that pixel at 1×, 4× and 16×', async ({
  page, account: _,
}) => {
  await page.goto(`/projects/${await makeProject(page.request, photo)}?step=draw`)
  await page.getByRole('button', { name: 'Select and correct' }).click()
  const viewer = page.getByRole('application')
  const zoomIn = page.getByRole('button', { name: 'Zoom in' })
  const level = page.getByLabel('Zoom level')
  await expect(level).not.toHaveText('100%')
  for (const [percent, side] of [['100%', 1], ['400%', 4], ['1600%', 16]] as const) {
    while ((await level.textContent()) !== percent) await zoomIn.click()
    const red = await findRed(page)
    expect(red.n).toBe(side * side)
    await page.mouse.click(red.x, red.y)
    await expect(viewer).toHaveAttribute('data-last-click', `${TARGET.x},${TARGET.y}`)
  }
  // Moved, too: by dragging, and with the keyboard.
  await page.mouse.move(300, 300)
  await page.mouse.down()
  await page.mouse.move(420, 260, { steps: 4 })
  await page.mouse.up()
  await viewer.press('ArrowLeft')
  const moved = await findRed(page)
  await page.mouse.click(moved.x, moved.y)
  await expect(viewer).toHaveAttribute('data-last-click', `${TARGET.x},${TARGET.y}`)
})

test('the wheel zooms around the pointer, Space pans, and brightening keeps the view', async ({
  page, account: _,
}) => {
  await page.goto(`/projects/${await makeProject(page.request, photo)}?step=draw`)
  await page.getByRole('button', { name: 'Select and correct' }).click()
  const viewer = page.getByRole('application')
  await page.getByRole('button', { name: 'Zoom in' }).click()
  const before = await findRed(page)
  await page.mouse.move(before.x, before.y)
  await page.mouse.wheel(0, -900)
  await expect(viewer).not.toHaveAttribute('data-scale', '1')
  const after = await findRed(page)
  expect(Math.hypot(after.x - before.x, after.y - before.y)).toBeLessThan(4)

  await page.keyboard.down('Space')
  await page.mouse.down()
  await page.mouse.move(before.x - 100, before.y + 50, { steps: 4 })
  await page.mouse.up()
  await page.keyboard.up('Space')
  const panned = await findRed(page)
  expect(panned.x - after.x).toBeCloseTo(-100, 0)
  expect(panned.y - after.y).toBeCloseTo(50, 0)

  const images = viewer.locator('img')
  const place = await images.first().getAttribute('style')
  const bright = page.getByRole('switch', { name: 'Brighten shadows' })
  await expect(bright).toContainText('For viewing only')
  await bright.click()
  await expect(images.nth(1)).toHaveCSS('opacity', '1')
  expect(await images.first().getAttribute('style')).toBe(place)
  await expect(images.nth(1)).toHaveCSS('transform', await images.first().evaluate((e) => getComputedStyle(e).transform))
  await page.screenshot({ path: 'test-results/ui3-bright.png' })
  await bright.click()
  await expect(images.nth(1)).toHaveCSS('opacity', '0')

  await page.getByRole('button', { name: 'Fit to screen' }).click()
  await expect(page.getByLabel('Zoom level')).not.toHaveText('100%')
  await page.goto(page.url().replace('draw', 'scale'))
  // Half of this photo is nearly black: the server says so.
  await expect(page.getByRole('heading', { name: 'About this photo' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui3-fit.png' })
})
