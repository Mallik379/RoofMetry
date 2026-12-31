import type { Page } from '@playwright/test'
import { getProject, GABLE, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { ownServer } from './billing.ts'
import { expect, makeProject, test } from './test.ts'

const photo = png(900, 700, () => [150, 140, 130])
const SHIFT = 12 // image pixels, upwards

/** What the stand-in answers; it never asks anybody on the internet. */
async function aiSays(doubts: { number: number; reason: string; up: number | null }[] | 'nonsense') {
  const answer = await fetch(`${process.env.API_URL}/test/ai`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ doubts }),
  })
  if (!answer.ok) throw new Error(await answer.text())
}
const timesAsked = async () => Number(await (await fetch(`${process.env.API_URL}/test/ai`)).text())
const corners = async (page: Page, id: string) => (await getProject(page, id)).outline.corners

test('without an AI service nothing is there', async ({ page, account: _ }) => {
  const id = await makeProject(page.request, photo)
  await saveOutline(page, id, GABLE)
  const asked = page.waitForResponse((r) => r.url().endsWith('/second-looks'))
  await page.goto(`/projects/${id}?step=check`)
  expect(((await (await asked).json()) as { service: null }).service).toBeNull()
  await expect(page.getByText('Need help placing a corner?')).toBeVisible()
  await expect(page.getByText(/second look/i)).toHaveCount(0)
})

test.describe('with an AI service', () => {
  let usual = async () => {}
  test.beforeAll(async () => {
    test.setTimeout(120_000)
    usual = await ownServer({})
  })
  test.afterAll(() => usual())

  test('no corner moves without a click on "Use it"', async ({ page, account: _ }) => {
    test.setTimeout(90_000)
    await aiSays([
      { number: 1, reason: 'The roof goes on under the tree.', up: SHIFT },
      { number: 3, reason: 'This follows a shadow.', up: SHIFT },
      { number: 4, reason: 'The border is hard to see.', up: null },
    ])
    const id = await makeProject(page.request, photo)
    await saveOutline(page, id, GABLE)
    const before = await corners(page, id)
    const saves: string[] = []
    page.on('request', (r) => { if (r.method() === 'PUT' && r.url().endsWith('/outline')) saves.push(r.url()) })
    await page.goto(`/projects/${id}?step=check`)
    const part = page.getByRole('region', { name: 'Second look' })
    const askedBefore = await timesAsked()

    // Before the first use it says where the photo goes, and "no" sends nothing.
    await part.getByRole('button', { name: 'Ask for a second look' }).click()
    const warning = page.getByRole('dialog', { name: 'Send the photo to Claude?' })
    await expect(warning).toContainText('go to Claude, a service outside this app')
    await warning.getByRole('button', { name: 'Do not send' }).click()
    expect(await timesAsked()).toBe(askedBefore)
    await part.getByRole('button', { name: 'Ask for a second look' }).click()
    await warning.getByRole('button', { name: 'Send it' }).click()

    // Marks with the reason, on the photo and in the list.
    await expect(part.getByRole('status')).toHaveText('Claude doubts 3 borders. It can be wrong, so you decide.')
    expect(await timesAsked()).toBe(askedBefore + 1)
    const items = part.getByRole('listitem')
    await expect(items).toHaveCount(3)
    await expect(page.getByRole('img', { name: 'Doubt 1: The roof goes on under the tree.' })).toBeVisible()
    await expect(items.nth(0)).toContainText('The roof goes on under the tree.')
    await expect(items.nth(2)).toContainText('It suggests no other line.')
    await expect(items.nth(2).getByRole('button')).toHaveText(['Keep mine'])

    // Looking and keeping move nothing.
    await items.nth(0).getByRole('button', { name: 'Show suggestion' }).click()
    await expect(page.locator('.line.suggested')).toHaveCount(1)
    await expect(page.locator('.label', { hasText: 'Suggested' })).toBeVisible()
    await page.screenshot({ path: 'test-results/ui30-look.png' })
    await items.nth(0).getByRole('button', { name: 'Hide suggestion' }).click()
    await expect(page.locator('.line.suggested')).toHaveCount(0)
    await items.nth(1).getByRole('button', { name: 'Keep mine' }).click()
    await expect(items).toHaveCount(2)
    await items.nth(1).getByRole('button', { name: 'Keep mine' }).click()
    await expect(items).toHaveCount(1)
    await page.reload()
    await expect(items).toHaveCount(1)
    await page.waitForTimeout(1000) // longer than the drawing waits before it saves itself
    expect(saves).toEqual([])
    expect(await corners(page, id)).toEqual(before)

    // "Use it" moves the two corners of this border, and nothing else.
    await items.nth(0).getByRole('button', { name: 'Use it' }).click()
    await expect(part.getByRole('status')).toHaveText('You decided about every doubt.')
    await expect.poll(async () => (await corners(page, id)).c1.y).toBeCloseTo(before.c1.y - SHIFT, 0)
    const after = await corners(page, id)
    expect(after.c2.y).toBeCloseTo(before.c2.y - SHIFT, 0)
    expect(after.c1.x).toBeCloseTo(before.c1.x, 0)
    for (const other of ['c3', 'c4', 'c5', 'c6']) expect(after[other]).toEqual(before[other])

    // One step back, and the doubt is open again.
    await page.getByRole('button', { name: 'Undo' }).click()
    await expect(items).toHaveCount(1)
    await expect.poll(async () => corners(page, id)).toEqual(before)
  })

  test('asked once only, and an answer that cannot be used changes nothing', async ({ page, account: _ }) => {
    await aiSays([])
    const id = await makeProject(page.request, photo)
    await saveOutline(page, id, GABLE)
    const before = await corners(page, id)
    await page.goto(`/projects/${id}?step=check`)
    const part = page.getByRole('region', { name: 'Second look' })
    await part.getByRole('button', { name: 'Ask for a second look' }).click()
    await page.getByRole('button', { name: 'Send it' }).click()
    await expect(part.getByRole('status')).toHaveText('Claude has no doubts about your borders.')
    await expect(part).toContainText('19 left today')
    await aiSays('nonsense')
    await part.getByRole('button', { name: 'Ask again' }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(part.getByRole('alert')).toHaveText('Claude gave no answer that can be used. Your drawing is as it was.')
    await expect(part).toContainText('18 left today')
    expect(await corners(page, id)).toEqual(before)

    // A drawing with an address and names on it is never sent.
    const plan = await makeProject(page.request, photo, { source_kind: 'drawing' })
    await saveOutline(page, plan, GABLE)
    await page.goto(`/projects/${plan}?step=check`)
    await expect(page.getByText('Need help placing a corner?')).toBeVisible()
    await expect(part).toHaveCount(0)
  })
})
