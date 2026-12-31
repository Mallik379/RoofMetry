import { companyOf, operator } from './billing.ts'
import { GABLE, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { join, setRole } from './people.ts'
import { requestPage } from './requests.ts'
import { expect, makeProject, newAccount, signUp, test } from './test.ts'

/** The table of UI-13, as far as the pages exist. A new page adds its item here too. */
const TABLE = {
  owner: ['New project', 'Projects', 'Requests', 'Request page', 'Prices', 'Team', 'Branding', 'Payments', 'API', 'Your data', 'Your account'],
  manager: ['New project', 'Projects', 'Requests', 'Request page', 'Prices', 'Team', 'Branding', 'Your account'],
  staff: ['New project', 'Projects', 'Requests', 'Your account'],
  customer: ['My requests', 'New request', 'Your account'],
  partner: ['Companies', 'Your account'],
}
/** Where the heading says more than the menu. */
const HEADINGS: Record<string, string> = { Companies: 'Companies you brought' }

for (const [role, items] of Object.entries(TABLE)) {
  test(`${role}: the menu shows what the table says, and every item leads somewhere`, async ({
    page, baseURL, browser,
  }) => {
    const account = newAccount()
    if (role === 'owner') await signUp(page.request, baseURL!, account)
    else {
      const owner = await browser.newContext()
      await signUp(owner.request, baseURL!)
      await requestPage(owner.request)
      if (role === 'partner') await operator('partner', await companyOf(owner.request), '--share', '10')
      await join(owner.request, page.request, role === 'manager' ? 'manager' : 'staff', account)
      await owner.close()
      if (role === 'customer' || role === 'partner') await setRole(account.email, role)
    }
    await page.context().clearCookies()
    await page.goto('/')
    await page.getByLabel('Email').fill(account.email)
    await page.getByLabel('Password').fill(account.password)
    await page.getByRole('button', { name: 'Sign in' }).click()

    const menu = page.getByRole('banner')
    await expect(menu.getByRole('link')).toHaveText(items)
    await expect(menu.getByRole('button', { name: 'Sign out' })).toBeVisible()
    for (const item of items) {
      await menu.getByRole('link', { name: item }).click()
      await expect(page.getByRole('main').getByRole('heading', { level: 1 })).toHaveText(HEADINGS[item] ?? item)
      await expect(page.getByRole('alert')).toHaveCount(0)
    }
    // A page that is not theirs leads to their own first page, not to a refusal.
    if (!items.includes('Team')) {
      for (const theirs of ['/team', '/branding', '/request-page', '/prices', '/software', '/settings/billing', '/settings/data', '/platform']) {
        await page.goto(theirs)
        await expect(page).toHaveURL(items.includes('Projects') ? /\/projects$/ : role === 'customer' ? /\/my-requests$/ : /\/partner$/)
      }
    }
  })
}

test('the whole menu works with the keyboard', async ({ page, account: _ }) => {
  await page.goto('/projects')
  const menu = page.getByRole('banner')
  await expect(menu.getByRole('link', { name: 'Payments' })).toBeVisible()
  await page.getByRole('link', { name: 'Skip to the content' }).focus()
  const order = [
    ['link', 'New project'], ['link', 'Projects'], ['link', 'Requests'],
    ['link', 'Request page'], ['link', 'Prices'], ['link', 'Team'],
    ['link', 'Branding'], ['link', 'Payments'], ['link', 'API'], ['link', 'Your data'],
    ['button', 'Fold the menu'], ['link', 'Your account'], ['button', 'Sign out'],
  ] as const
  for (const [kind, name] of order) {
    await page.keyboard.press('Tab')
    await expect(menu.getByRole(kind, { name, exact: true })).toBeFocused()
  }
  for (let i = 0; i < 7; i++) await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Team', exact: true })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Team' })).toHaveAttribute('aria-current', 'page')
  await menu.getByRole('button', { name: 'Sign out' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
})

test('it folds in the editor, shows names as tooltips, and remembers the choice', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, () => [120, 130, 110]))
  await saveOutline(page, id, GABLE)
  const menu = page.getByRole('banner')
  const width = async () => Math.round((await menu.boundingBox())!.width)
  await page.goto('/projects')
  await expect(menu.getByRole('link', { name: 'Projects' })).toBeVisible()
  expect(await width()).toBe(232)
  await page.goto(`/projects/${id}`)
  await expect.poll(width).toBe(60)
  const team = menu.getByRole('link', { name: 'Team' })
  await team.hover()
  await expect(team.getByText('Team')).toBeInViewport()
  const tip = (await team.getByText('Team').boundingBox())!
  expect(tip.x).toBeGreaterThanOrEqual(60)
  expect(tip.width).toBeGreaterThan(30)
  // Really on top of the photo, not behind it. The tooltip lets clicks through, so that is
  // switched off for the question.
  const onTop = await team.getByText('Team').evaluate((name) => {
    name.style.pointerEvents = 'auto'
    const { x, y, width, height } = name.getBoundingClientRect()
    return document.elementFromPoint(x + width / 2, y + height / 2) === name
  })
  expect(onTop).toBe(true)
  await page.screenshot({ path: 'test-results/ui13-editor.png' })

  await menu.getByRole('button', { name: 'Open the menu' }).click()
  await expect.poll(width).toBe(232)
  await page.reload()
  await expect.poll(width).toBe(232)
  await page.goto('/projects')
  await menu.getByRole('button', { name: 'Fold the menu' }).click()
  await page.reload()
  await expect.poll(width).toBe(60)
})

test('on a phone it opens from a button', async ({ page, account: _ }) => {
  await page.setViewportSize({ width: 390, height: 780 })
  await page.goto('/projects')
  const menu = page.getByRole('banner')
  const button = menu.getByRole('button', { name: 'Menu', exact: true })
  await expect(button).toHaveAttribute('aria-expanded', 'false')
  await expect(menu.getByRole('link', { name: 'Team' })).toBeHidden()
  await button.click()
  await expect(menu.getByRole('link', { name: 'Team' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui13-phone.png' })
  await page.keyboard.press('Escape')
  await expect(menu.getByRole('link', { name: 'Team' })).toBeHidden()
  await expect(button).toBeFocused()
  await button.click()
  await menu.getByRole('link', { name: 'Team' }).click()
  await expect(page.getByRole('heading', { name: 'Team', exact: true })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Team' })).toBeHidden()
})

test('somebody in two companies changes between them', async ({ page, browser, baseURL }) => {
  const mine = { ...newAccount(), company: 'Birch Roofs' }
  await signUp(page.request, baseURL!, mine)
  await makeProject(page.request, png(600, 400, () => [120, 130, 110]), { name: 'Birch barn' })
  const other = await browser.newContext()
  await signUp(other.request, baseURL!)
  await join(other.request, page.request, 'staff', mine)

  await page.goto('/projects')
  const menu = page.getByRole('banner')
  await expect(menu.getByRole('link', { name: 'Team' })).toHaveCount(0) // staff at Alder Roofing
  const second = await page.context().newPage()
  await second.goto('/account')
  await expect(second.getByRole('banner')).toContainText('Alder Roofing')

  const name = menu.getByRole('button', { name: 'Alder Roofing (change the company)' })
  await name.click()
  await expect(menu.getByRole('list', { name: 'Your companies' }).getByRole('button')).toHaveText([
    'Alder RoofingStaff', 'Birch RoofsOwner',
  ])
  await page.screenshot({ path: 'test-results/ui13-companies.png' })
  await page.keyboard.press('Escape')
  await expect(name).toBeFocused()
  await page.keyboard.press('Enter')
  await menu.getByRole('button', { name: /Birch Roofs/ }).click()
  await expect(page.getByRole('link', { name: 'Birch barn' })).toBeVisible()
  await expect(menu.getByRole('link', { name: 'Team' })).toBeVisible()
  await expect(second.getByRole('banner')).toContainText('Birch Roofs')

  // The session ends. Signing in starts in the first company; the page goes on in this one.
  await page.request.post(`${baseURL}/api/auth/logout`)
  await menu.getByRole('link', { name: 'Team' }).click()
  const dialog = page.getByRole('dialog', { name: 'Please sign in again' })
  await dialog.getByLabel('Password').fill(mine.password)
  await dialog.getByRole('button', { name: 'Sign in and save' }).click()
  await expect(dialog).toBeHidden()
  await expect(menu).toContainText('Birch Roofs')
  await expect(page.getByRole('main').getByText(mine.email).first()).toBeVisible()
  await other.close()
})
