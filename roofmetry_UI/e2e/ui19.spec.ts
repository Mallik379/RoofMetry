import type { Locator, Page } from '@playwright/test'
import { clickAt, GABLE, getProject, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, prepare, test } from './test.ts'

const jobIn = (page: Page) => /jobs\/([0-9a-f-]{36})$/.exec(page.url())![1]!
const api = async (page: Page, path: string) => (await page.request.get(`${process.env.UI_URL}/api${path}`)).json()

/** Only the Tab key, as somebody without a mouse gets there. */
async function tabTo(page: Page, to: Locator) {
  for (let i = 0; i < 40; i++) {
    if (await to.evaluate((e) => e === document.activeElement).catch(() => false)) return
    await page.keyboard.press('Tab')
  }
  await expect(to).toBeFocused()
}

const roof = () => {
  const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
  const keys = ['c1|c2', 'c2|c3', 'c3|c4', 'c1|c4', 'c3|c5', 'c5|c6', 'c4|c6']
  return {
    ...GABLE,
    sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
    edge_notes: Object.fromEntries(keys.map((k) => [k, { type: null, review: 'confirmed' }])),
  }
}

/** A job of uploads: the first is confirmed, the second drawn, the others empty. */
async function job(page: Page, labels: string[]) {
  const ids: string[] = []
  for (const label of labels) {
    ids.push(await makeProject(page.request, png(900, 700, () => [110, 170, 80]), { name: `Cedar Court - ${label}` }))
  }
  for (const id of ids.slice(0, 2)) await saveOutline(page, id, roof())
  await page.request.post(`${process.env.UI_URL}/api/projects/${ids[0]}/confirm`, { data: { revision: 1 } })
  const answer = await page.request.post(`${process.env.UI_URL}/api/groups`, {
    data: { name: 'Cedar Court', address: '200 Cedar Court', buildings: ids.map((project_id, i) => ({ project_id, label: labels[i] })) },
  })
  if (!answer.ok()) throw new Error(await answer.text())
  return { id: ((await answer.json()) as { id: string }).id, ids }
}

test('20 buildings are picked and named with the keyboard alone', async ({ page, account: _ }) => {
  test.setTimeout(120_000)
  // Any use of the mouse would make this test worthless.
  for (const name of ['click', 'down', 'move'] as const) {
    page.mouse[name] = () => { throw new Error('no mouse here') }
  }
  const { keyboard } = page
  await page.goto('/projects/new')
  await tabTo(page, page.getByRole('radio', { name: 'Find by address' }))
  await keyboard.press('ArrowDown')
  await keyboard.press('ArrowDown')
  await expect(page.getByRole('radio', { name: 'Several buildings' })).toBeChecked()
  await tabTo(page, page.getByLabel('Address of the roof'))
  await keyboard.type('20 E Sample St, Lexington, KY')
  await keyboard.press('Enter')
  await tabTo(page, page.getByLabel('Name of the job'))
  await keyboard.type('Cedar Court')
  await keyboard.press('Enter')

  const list = page.getByRole('list', { name: 'Buildings on the photo' })
  await expect(list.getByRole('checkbox')).toHaveCount(20)
  await tabTo(page, list.getByRole('checkbox').first())
  for (let n = 1; n <= 20; n++) {
    await keyboard.press('Space')
    await expect(page.getByRole('textbox', { name: `Name of building ${n}`, exact: true })).toBeFocused()
    await keyboard.type(`House ${n}`) // the proposed name is selected, so this replaces it
    await keyboard.press('Enter')
  }
  const start = page.getByRole('button', { name: 'Measure 20 buildings' })
  await expect(start).toBeFocused()
  await page.screenshot({ path: 'test-results/ui19-pick.png' })
  await keyboard.press('Enter')
  await page.waitForURL(/projects\/jobs\//)
  await expect(page.getByRole('heading', { name: 'Cedar Court' })).toBeVisible()
  const made = await api(page, `/groups/${jobIn(page)}`)
  expect(made.items.map((b: { label: string }) => b.label)).toEqual(Array.from({ length: 20 }, (_, i) => `House ${i + 1}`))
  await expect(page.getByText('Preparing', { exact: true })).toHaveCount(20)
})

test('buildings are clicked in order, also one without an outline, and one failing stops nobody', async ({ page, account: _ }) => {
  await page.goto('/projects/new')
  await page.getByRole('radio', { name: 'Several buildings' }).check()
  await page.getByLabel('Address of the roof').fill('12 E Sample St, Lexington, KY')
  await page.getByLabel('Address of the roof').press('Enter')
  await page.getByLabel('Name of the job').fill('Sample Street')
  await page.getByRole('button', { name: 'Next, pick the buildings' }).click()
  await expect(page.getByRole('heading', { name: 'Which buildings?' })).toBeVisible()
  await expect(page.getByRole('checkbox', { checked: true })).toHaveCount(0)
  // The neighbour first: 28 m to the right and 4 m up, at 7.5 pixels per metre.
  await clickAt(page, 600 + 28 * 7.5, 600 - 4 * 7.5)
  await expect(page.getByLabel('Name of building 1')).toBeFocused()
  await expect(page.getByRole('button', { name: 'Measure 1 building' })).toBeDisabled()
  await clickAt(page, 600, 600)
  await page.getByRole('button', { name: 'Mark a building without an outline' }).click()
  await clickAt(page, 300, 900)
  await expect(page.getByText('3 buildings picked')).toBeVisible()
  await page.getByLabel('Name of building 3').fill('building 1')
  await page.getByRole('button', { name: 'Measure 3 buildings' }).click()
  await expect(page.getByText('Another building has this name.')).toHaveCount(2)
  await page.getByLabel('Name of building 3').fill('Shed')
  await page.getByRole('button', { name: 'Measure 3 buildings' }).click()
  await page.waitForURL(/projects\/jobs\//)

  const { items } = await api(page, `/groups/${jobIn(page)}`)
  const id = (label: string) => items.find((b: { label: string }) => b.label === label).project_id
  await prepare(id('Building 2'))
  await prepare(id('Building 1'), { photos_down: true })
  await page.reload()
  await expect(page.getByRole('row', { name: /Building 1/ })).toContainText('Not prepared')
  await expect(page.getByRole('row', { name: /Building 1/ })).toContainText('could not be reached')
  await expect(page.getByRole('row', { name: /Shed/ })).toContainText('Preparing')
  await expect(page.getByRole('row', { name: /Building 2/ })).toContainText('Not confirmed')
})

test('the job page: states, totals, the combined report, adding and taking out', async ({ page, account: _ }) => {
  const { id, ids } = await job(page, ['Building 1, office', 'Building 2, north', 'Building 10'])
  await page.goto('/projects')
  await expect(page.getByText('1 of 3 confirmed')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui19-projects.png' })
  await page.getByRole('region', { name: 'Jobs with several buildings' }).getByRole('link', { name: 'Cedar Court' }).click()
  await expect(page.getByRole('row')).toHaveCount(4 + 3) // the heads, three buildings, three totals
  const row = (name: string) => page.getByRole('row', { name })
  await expect(row('Building 1, office')).toContainText('Confirmed')
  await expect(row('Building 1, office')).toContainText('963 sq ft')
  await expect(row('Building 2, north')).toContainText('Ready to confirm')
  await expect(row('Building 10')).toContainText('Draw by hand')
  await expect(row('Building 10')).toContainText('Not available yet')
  const totals = page.getByRole('complementary', { name: 'Totals' })
  await expect(totals.getByRole('row', { name: 'Buildings ready' })).toContainText('1 of 3')
  await expect(totals.getByRole('row', { name: 'With 10% waste' })).toContainText('1,059 sq ft')
  await expect(totals.getByText('It names Building 2, north and Building 10 as missing.')).toBeVisible()
  await totals.getByRole('button', { name: 'Make combined report' }).click()
  const [file] = await Promise.all([
    page.waitForEvent('download'), totals.getByRole('link', { name: 'Download report 1' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('200 Cedar Court - Buildings Report 1.pdf')
  await page.screenshot({ path: 'test-results/ui19-job.png' })

  await page.getByRole('link', { name: 'Add a building' }).click()
  await expect(page.getByRole('heading', { name: 'Add buildings to Cedar Court' })).toBeVisible()
  // The menu leads out of the job, to a new project.
  await page.getByRole('link', { name: 'New project' }).click()
  await expect(page.getByRole('heading', { name: 'New project' })).toBeVisible()
  await page.goBack() // one address, one step back: to the job
  await page.getByRole('link', { name: 'Add a building' }).click()
  await expect(page.getByRole('heading', { name: 'Add buildings to Cedar Court' })).toBeVisible()
  await page.getByRole('radio', { name: 'Add a file for each building' }).check()
  await page.locator('input[type=file]').setInputFiles([
    { name: 'garage.png', mimeType: 'image/png', buffer: png(600, 450, () => [90, 90, 90]) },
  ])
  await page.getByLabel('garage.png', { exact: true }).fill('Garage')
  await page.getByRole('button', { name: 'Add to the job' }).click()
  await expect(row('Garage')).toContainText('Draw by hand')

  await page.getByRole('button', { name: 'Take Building 10 out of the job' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Take it out' }).click()
  await expect(page.getByRole('row', { name: 'Building 10' })).toHaveCount(0)
  expect((await getProject(page, ids[2]!)).group).toBeNull() // the project itself is still there
  await page.getByRole('button', { name: 'Delete this job' }).click()
  await expect(page.getByRole('dialog')).toContainText('All 3 buildings')
  await page.getByRole('button', { name: 'Delete the job' }).click()
  await page.waitForURL(/projects$/)
  expect((await page.request.get(`${process.env.UI_URL}/api/groups/${id}`)).status()).toBe(404)
})

test('files: one that cannot be used keeps the others, and trying again sends only that one', async ({ page, account: _ }) => {
  await page.goto('/projects/new')
  await page.getByRole('radio', { name: 'Several buildings' }).check()
  await page.getByRole('radio', { name: 'Add a file for each building' }).check()
  await page.getByLabel('Name of the job').fill('Harbor Street')
  const input = page.locator('input[type=file]')
  const good = (name: string) => ({ name, mimeType: 'image/png', buffer: png(600, 450, () => [90, 90, 90]) })
  await input.setInputFiles([good('one.png'), { name: 'two.png', mimeType: 'image/png', buffer: Buffer.from('hello') }])
  await expect(page.getByLabel('two.png', { exact: true })).toHaveValue('Building 2')
  let sent = 0
  page.on('request', (r) => void (r.method() === 'POST' && r.url().endsWith('/api/projects') && sent++))
  await page.getByRole('button', { name: 'Create the job' }).click()
  await expect(page.getByText(/This file is not a PDF/)).toBeVisible()
  expect(sent).toBe(2)
  await page.screenshot({ path: 'test-results/ui19-files.png' })
  await expect(page.getByText('Uploaded', { exact: true })).toHaveCount(1)
  await expect(page.getByRole('button', { name: 'Remove one.png' })).toHaveCount(0) // it is sent already
  await page.getByRole('button', { name: 'Remove two.png' }).click()
  await input.setInputFiles([good('three.png')])
  await page.getByRole('button', { name: 'Create the job' }).click()
  await page.waitForURL(/projects\/jobs\//)
  expect(sent).toBe(3)
  await expect(page.getByRole('link', { name: 'Building 1', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Building 2', exact: true })).toBeVisible()
})

test('Next building saves the drawing and goes on without the list', async ({ page, account: _ }) => {
  const { id, ids } = await job(page, ['A', 'B', 'C'])
  await page.goto(`/projects/${ids[1]}?step=results`)
  await expect(page.getByText('B of Cedar Court')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui19-next.png' })
  await page.getByLabel('Waste allowance').fill('12')
  await page.getByRole('button', { name: 'Next building' }).click()
  await page.waitForURL(new RegExp(ids[2]!))
  await expect(page.getByText('C of Cedar Court')).toBeVisible()
  expect((await getProject(page, ids[1]!)).outline.waste_pct).toBe(12)
  // A is confirmed, so after C comes B again.
  await page.getByRole('button', { name: 'Next building' }).click()
  await page.waitForURL(new RegExp(ids[1]!))
  await page.request.delete(`${process.env.UI_URL}/api/groups/${id}/buildings/${ids[2]}`)
  await page.getByRole('button', { name: 'Next building' }).click()
  await page.waitForURL(/projects\/jobs\//) // nothing else is open: back to the list
})
