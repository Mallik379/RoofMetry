import type { Page } from '@playwright/test'
import { clickAt, dragTo, GABLE, getProject, saveOutline, screenPoint } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const KEYS = ['c1|c2', 'c2|c3', 'c3|c4', 'c1|c4', 'c3|c5', 'c5|c6', 'c4|c6']
const notes = (keys: string[]) => Object.fromEntries(keys.map((k) => [k, { type: null, review: 'confirmed' }]))

/** The gable of 10 × 8 m, or a flat roof of the same size, confirmed. */
async function confirmed(page: Page, pitch12 = 6) {
  const id = await makeProject(page.request, png(900, 700, () => [110, 170, 80]))
  const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
  await saveOutline(page, id, {
    ...GABLE,
    sections: GABLE.sections.map((s) => ({ ...s, pitch12, low_edge: pitch12 ? low[s.id] : null })),
    edge_notes: notes(KEYS),
  })
  await confirm(page, id)
  return id
}

async function confirm(page: Page, id: string) {
  const { revision } = await getProject(page, id)
  const answer = await page.request.post(`${process.env.UI_URL}/api/projects/${id}/confirm`, { data: { revision } })
  if (!answer.ok()) throw new Error(await answer.text())
}

const parts = (page: Page, tab: string) => ({
  options: page.getByRole('region', { name: 'Options' }),
  panel: page.getByRole('complementary', { name: tab }),
  tab: page.getByRole('navigation', { name: 'Steps' }).getByRole('button', { name: tab }),
  value: (name: string) => page.getByRole('complementary', { name: tab })
    .getByRole('row', { name: new RegExp(`^${name}`) }).getByRole('cell'),
})
const stored = async (page: Page, id: string, product: string) =>
  (await page.request.get(`${process.env.UI_URL}/api/projects/${id}/takeoffs/${product}`)).json()

test('a changed and confirmed roof updates every product, and the options stay', async ({ page, account: _ }) => {
  test.setTimeout(120_000)
  const id = await confirmed(page)
  await page.goto(`/projects/${id}?step=gutter`)

  const gutters = parts(page, 'Gutters')
  await gutters.panel.getByRole('button', { name: 'Work out the gutters' }).click()
  await expect(gutters.panel.getByRole('group', { name: 'Gutter' })).toContainText('65.6 ft')
  await gutters.options.getByLabel('Downspout every').fill('20')
  await expect(gutters.value('Downspouts')).toHaveText('4')

  const fascia = parts(page, 'Fascia')
  await fascia.tab.click()
  await fascia.panel.getByRole('button', { name: 'Work out the fascia' }).click()
  await expect(fascia.panel.getByRole('group', { name: 'Fascia' })).toContainText('124.3 ft')
  await expect(fascia.value('Boards')).toHaveText('9')
  await expect(fascia.panel.getByRole('row', { name: /^Face of the boards/ })).toContainText('Not available. Enter the height of the board to get this.')
  await fascia.options.getByLabel('Board height').fill('6')
  await expect(fascia.value('Face of the boards')).toHaveText('62 sq ft')

  const siding = parts(page, 'Siding')
  await siding.tab.click()
  await siding.panel.getByRole('button', { name: 'Work out the siding' }).click()
  await expect(siding.panel.getByRole('group', { name: 'Siding' })).toContainText('Not available. Enter the height of the eaves')
  await siding.options.getByLabel('Height to the eave').fill(`9' 10"`)
  await expect(siding.panel.getByRole('group', { name: 'Siding' })).toContainText('Estimated.')
  const wall = await siding.value('All walls').innerText()

  const flat = parts(page, 'Commercial')
  await flat.tab.click()
  await flat.panel.getByRole('button', { name: 'Work out the commercial roof' }).click()
  await flat.options.getByLabel('Waste').fill('25')
  await expect(flat.panel.getByRole('row', { name: /^Drains/ })).toContainText('Not available.')

  // Leave at once: what was typed last must not be lost.
  await flat.options.getByLabel('Height of curbs').fill('12')
  await fascia.tab.click()
  await expect(fascia.options.getByLabel('Board height')).toHaveValue('6')
  await expect.poll(async () => (await stored(page, id, 'commercial')).options)
    .toMatchObject({ waste_pct: 25, curb_height_m: expect.closeTo(0.3048, 4) })

  // The house becomes 12 m long instead of 10.
  const now = await getProject(page, id)
  const corners = structuredClone(now.outline.corners)
  for (const c of ['c2', 'c3', 'c5']) corners[c].x += 80
  await saveOutline(page, id, { ...now.outline, corners, edge_notes: notes(KEYS) }, now.revision)
  await page.reload()
  await expect(fascia.panel.getByText(/These numbers belong to version 1/)).toBeVisible()
  await expect(fascia.panel.getByRole('group', { name: 'Fascia' })).toContainText('124.3 ft')
  await expect(fascia.options.getByRole('textbox')).toHaveCount(0) // nothing to change yet
  await fascia.panel.getByRole('button', { name: 'Look at the results and confirm' }).click()
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 2 is confirmed')).toBeVisible()

  await gutters.tab.click()
  await expect(gutters.panel.getByRole('group', { name: 'Gutter' })).toContainText('78.7 ft')
  await expect(gutters.options.getByLabel('Downspout every')).toHaveValue('20')
  await fascia.tab.click()
  await expect(fascia.panel.getByRole('group', { name: 'Fascia' })).toContainText('137.4 ft')
  await expect(fascia.options.getByLabel('Board height')).toHaveValue('6')
  await siding.tab.click()
  await expect(siding.options.getByLabel('Height to the eave')).toHaveValue('9.83')
  await expect(siding.value('All walls')).not.toHaveText(wall)
  await flat.tab.click()
  await expect(flat.options.getByLabel('Waste')).toHaveValue('25')
  await expect(flat.options.getByLabel('Height of curbs')).toHaveValue('12')
  await expect(flat.panel.getByText('From version 2 of the roof')).toBeVisible()

  await flat.panel.getByRole('button', { name: 'Go to the report' }).click()
  for (const name of ['Roof', 'Gutters', 'Fascia', 'Siding', 'Commercial roof']) {
    await expect(page.getByRole('checkbox', { name, exact: true })).toBeChecked()
  }
})

test('downspouts are dragged along the eave, added and removed, also with the keyboard', async ({ page, account: _ }) => {
  const id = await confirmed(page)
  await page.goto(`/projects/${id}?step=gutter`)
  const { options, panel, value } = parts(page, 'Gutters')
  await panel.getByRole('button', { name: 'Work out the gutters' }).click()
  await expect(value('Downspouts')).toHaveText('2')
  await expect(panel.getByRole('row', { name: /^Downspouts/ })).toContainText('Proposed.')
  await expect(value('End caps')).toHaveText('4')
  const spouts = async () => (await stored(page, id, 'gutter')).options.downspouts
  const first = (await stored(page, id, 'gutter')).result.drawing.downspouts[0]

  // Pulled away from the eave it stays on it.
  await dragTo(page, [first.x, first.y], [400, first.y + (first.y < 300 ? -30 : 30)])
  await expect.poll(async () => (await spouts())?.[0].t).toBeCloseTo(0.5, 1)
  await expect(panel.getByRole('row', { name: /^Downspouts/ })).toContainText('Calculated. Placed by a person.')

  await options.getByRole('button', { name: 'Add a downspout' }).click()
  await clickAt(page, 300, 201)
  await expect(value('Downspouts')).toHaveText('3')
  await page.screenshot({ path: 'test-results/ui18-gutters.png' })
  const third = page.getByRole('button', { name: 'Downspout 3', exact: true })
  const before = (await spouts())[2].t
  await third.focus()
  await page.keyboard.press('Shift+ArrowRight')
  await expect.poll(async () => (await spouts())[2].t).toBeCloseTo(before + 10 / 400, 3)
  // Undo belongs to the drawing of the roof, which must stay confirmed.
  await page.keyboard.press('Control+z')
  await expect(page.getByRole('button', { name: 'Undo' })).toBeDisabled()
  await page.keyboard.press('Delete')
  await expect(value('Downspouts')).toHaveText('2')
  await options.getByRole('button', { name: 'Use the app’s proposal' }).click()
  await expect(panel.getByRole('row', { name: /^Downspouts/ })).toContainText('Proposed.')
  expect(await spouts()).toBeNull()

  await options.getByLabel('Heaviest rain').fill('20')
  await expect(value('Downspouts')).toHaveText('4')
  await options.getByLabel('Downspout every').fill('5')
  await expect(options.getByRole('alert')).toHaveText('Type a number from 10 to 80.')
  await expect(value('Downspouts')).toHaveText('4') // the wrong number is not used
})

test('siding: windows per side, and they stay on their wall when north is told', async ({ page, account: _ }) => {
  const id = await confirmed(page)
  await page.goto(`/projects/${id}?step=siding`)
  const { options, panel, value } = parts(page, 'Siding')
  await panel.getByRole('button', { name: 'Work out the siding' }).click()
  await expect(options.getByRole('button', { name: 'Add an opening' })).toBeDisabled()
  await options.getByLabel('Height to the eave').fill('10')
  await expect(page.getByRole('img', { name: /^Side [ABCD], / })).toHaveCount(4)
  await options.getByRole('button', { name: 'Add an opening' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add an opening' })
  await dialog.getByLabel('Side').selectOption('Side B')
  await dialog.getByLabel('Width in feet').fill('three')
  await dialog.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(dialog.getByText(/Type feet such as 40/).first()).toBeVisible()
  await dialog.getByLabel('Width in feet').fill('3')
  await dialog.getByLabel('Height in feet').fill('4')
  await dialog.getByLabel('How many').fill('2')
  await dialog.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(value('Openings')).toHaveText('24 sq ft')
  await expect(options.getByText('Side B')).toBeVisible()
  // B is the right side of the picture. With north to the right that wall is the north one.
  await options.getByLabel('Which way is north on the picture?').selectOption('To the right')
  await expect(options.getByRole('listitem')).toContainText('North 2 × 3 ft by 4 ft')
  await expect(page.getByRole('img', { name: /^North, / })).toBeVisible()
  await expect(value('Openings')).toHaveText('24 sq ft')
  await page.screenshot({ path: 'test-results/ui18-siding.png' })
  await options.getByRole('button', { name: /^Remove North/ }).click()
  await expect(value('Openings')).toHaveText('0 sq ft')
})

test('commercial: mark parapets, draw an object, place and move a drain', async ({ page, account: _ }) => {
  const id = await confirmed(page, 0)
  await page.goto(`/projects/${id}?step=commercial`)
  const { options, panel, value } = parts(page, 'Commercial')
  await panel.getByRole('button', { name: 'Work out the commercial roof' }).click()
  await expect(panel.getByRole('group', { name: 'Low-slope area' })).toContainText('861 sq ft')
  await expect(panel.getByRole('row', { name: /^Parapets/ })).toContainText('Not available.')

  await options.getByRole('button', { name: 'Parapet', exact: true }).click()
  await clickAt(page, 400, 201)
  await expect(value('Parapets')).toHaveText('32.8 ft')
  await options.getByRole('button', { name: 'Put one on every outer border' }).click()
  await expect(value('Parapets')).toHaveText('118.1 ft')
  await clickAt(page, 400, 201) // a second click takes it away
  await expect(value('Parapets')).toHaveText('85.3 ft')

  await options.getByRole('button', { name: 'Object', exact: true }).click()
  for (const [x, y] of [[300, 240], [340, 240], [340, 280], [300, 280], [300, 240]] as const) await clickAt(page, x, y)
  await expect(value('Rooftop objects')).toHaveText('1')
  // 4 m around, 0.2 m high: 0.8 m².
  await expect(value('Curbs round the objects')).toHaveText('9 sq ft')

  await options.getByRole('button', { name: 'Drain', exact: true }).click()
  await clickAt(page, 500, 450)
  await expect(value('Drains')).toHaveText('1')
  await dragTo(page, [500, 450], [540, 470])
  await expect.poll(async () => Math.round((await stored(page, id, 'commercial')).options.drains[0].x)).toBe(540)

  await options.getByLabel('Height of level 1').fill('20')
  await expect(panel.getByRole('row', { name: /^Level 1, height/ })).toContainText('20.0 ft')
  await page.screenshot({ path: 'test-results/ui18-commercial.png' })
  await options.getByRole('button', { name: 'Select', exact: true }).click()
  await clickAt(page, 320, 260)
  await options.getByRole('button', { name: 'Remove object 1' }).click()
  await expect(value('Rooftop objects')).toHaveText('0')
  await expect(options.getByText('You said that there are none.')).toBeVisible()
})

test('before the roof is confirmed, a product says so and leads there', async ({ page, account: _ }) => {
  const id = await makeProject(page.request, png(900, 700, () => [110, 170, 80]))
  await saveOutline(page, id, GABLE)
  await page.goto(`/projects/${id}?step=gutter`)
  const { panel } = parts(page, 'Gutters')
  await expect(panel.getByText('Confirm the roof first.')).toBeVisible()
  await panel.getByRole('button', { name: 'Look at the results and confirm' }).click()
  await expect(page.getByRole('complementary', { name: 'Results' })).toBeVisible()
})

test('the most sections a drawing can have, on 40,000 m², can still be edited', async ({ page, account: _ }) => {
  test.setTimeout(120_000)
  // 4 pixels per metre, 267 × 150 m in all.
  const across = 20
  const down = Number(process.env.SECTIONS ?? 300) / across
  const [w, h] = [53.333, 600 / down]
  const id = await makeProject(page.request, png(1200, 700, () => [150, 150, 150]))
  const corners: Record<string, { x: number; y: number }> = {}
  const at = (i: number, k: number) => `c${k * (across + 1) + i + 1}`
  for (let k = 0; k <= down; k++) for (let i = 0; i <= across; i++) corners[at(i, k)] = { x: 60 + i * w, y: 40 + k * h }
  const sections = Array.from({ length: across * down }, (_, n) => {
    const [i, k] = [n % across, Math.floor(n / across)]
    return { id: `s${n + 1}`, label: `S${n + 1}`, corners: [at(i, k), at(i + 1, k), at(i + 1, k + 1), at(i, k + 1)], pitch12: 0 }
  })
  await saveOutline(page, id, {
    ...GABLE, corners, sections,
    references: [
      { id: 'r1', a: { x: 60, y: 40 }, b: { x: 1126.66, y: 40 }, length_m: 266.665 },
      { id: 'r2', a: { x: 60, y: 40 }, b: { x: 60, y: 640 }, length_m: 150 },
    ],
  })
  await page.goto(`/projects/${id}?step=draw`)
  const corner = corners[at(10, 5)]!
  await expect(page.locator('.section')).toHaveCount(across * down)
  await page.getByRole('button', { name: 'Fit to screen' }).click()
  const [from, to] = [await screenPoint(page, corner.x, corner.y), await screenPoint(page, corner.x + 15, corner.y + 10)]
  await page.mouse.move(from.x, from.y)
  await page.mouse.down()
  const began = Date.now()
  const steps = 20
  for (let i = 1; i <= steps; i++) {
    await page.mouse.move(from.x + ((to.x - from.x) * i) / steps, from.y + ((to.y - from.y) * i) / steps)
    await page.evaluate(() => new Promise(requestAnimationFrame))
  }
  const each = (Date.now() - began) / steps
  await page.mouse.up()
  console.log(`${across * down} sections: ${Math.round(each)} ms for each step of a drag`)
  expect(each).toBeLessThan(200)
  await expect.poll(async () => (await getProject(page, id)).outline.corners[at(10, 5)].x, { timeout: 30_000 }).toBeGreaterThan(corner.x + 5)
})
