import { join, linkFor } from './people.ts'
import { expect, newAccount, test } from './test.ts'

test('the last owner cannot be removed, and the page says why', async ({ page, account, browser }) => {
  await page.goto('/team')
  const row = (email: string) => page.getByRole('row').filter({ hasText: email })
  const me = row(account.email)
  await expect(me).toContainText('Owner')
  await expect(me).toContainText('The last owner cannot be removed. Make somebody else an owner first.')
  await expect(me.getByRole('button')).toHaveCount(0)
  await expect(me.getByRole('combobox')).toHaveCount(0)

  const theirs = await browser.newContext()
  const kim = await join(page.request, theirs.request, 'manager')
  await page.reload()
  await row(kim.email).getByRole('combobox').selectOption('owner')
  const dialog = page.getByRole('dialog', { name: `Make ${kim.email} an owner?` })
  await dialog.getByRole('button', { name: 'Keep as it is' }).click()
  await expect(row(kim.email).getByRole('combobox')).toHaveValue('manager')
  await row(kim.email).getByRole('combobox').selectOption('owner')
  await dialog.getByRole('button', { name: 'Change the role' }).click()
  await expect(page.getByText(`${kim.email}: the role is now owner.`)).toBeVisible()

  // With a second owner the first one may leave. The other tab does not know that yet,
  // and gets the reason from the server.
  const other = await theirs.newPage()
  await other.goto(`${process.env.UI_URL}/team`)
  await expect(other.getByRole('button', { name: 'Leave' })).toBeVisible()
  await me.getByRole('button', { name: 'Leave' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Leave the company' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await other.getByRole('button', { name: 'Leave' }).click()
  await other.getByRole('dialog').getByRole('button', { name: 'Leave the company' }).click()
  await expect(other.getByRole('dialog').getByRole('alert')).toContainText('This is the last owner')
  await theirs.close()
})

test('invite by email, join, change the role, remove, and the activity log', async ({
  page, account, browser,
}) => {
  await page.goto('/team')
  const jo = newAccount()
  await page.getByLabel('Email').fill(jo.email)
  await page.getByRole('button', { name: 'Send invite' }).click()
  await expect(page.getByText(`The invite for ${jo.email} is on its way.`)).toBeVisible()
  const row = page.getByRole('row').filter({ hasText: jo.email })
  await expect(row).toContainText('Not joined yet')
  await row.getByRole('button', { name: 'Cancel' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel the invite' }).click()
  await expect(row).toHaveCount(0)
  const dead = await linkFor(jo.email, 'invite')

  await page.getByLabel('Email').fill(jo.email)
  await page.getByRole('button', { name: 'Send invite' }).click()
  await expect(row).toContainText('Staff')
  const theirs = await browser.newContext({ baseURL: process.env.UI_URL })
  const joining = await theirs.newPage()
  await joining.goto(dead)
  await expect(joining.getByRole('alert')).toContainText('was withdrawn or is too old')
  await joining.goto('about:blank')
  await joining.goto(await linkFor(jo.email, 'invite'))
  await expect(joining.getByRole('heading', { name: `Join ${account.company}` })).toBeVisible()
  await expect(joining.getByText('You are invited as staff.')).toBeVisible()
  await joining.getByLabel('Password').fill('too short')
  await joining.getByRole('button', { name: 'Join' }).click()
  await expect(joining.getByText('This password is too short.')).toBeVisible()
  await joining.screenshot({ path: 'test-results/ui15-join.png' })
  await joining.getByLabel('Password').fill(jo.password)
  await joining.getByRole('button', { name: 'Join' }).click()
  await expect(joining.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()

  await page.reload()
  await row.getByRole('combobox').selectOption('manager')
  await page.getByRole('dialog').getByRole('button', { name: 'Change the role' }).click()
  const log = page.getByRole('region', { name: 'Latest activity' })
  await expect(log.getByRole('listitem').first()).toContainText(`changed ${jo.email} from staff to manager`)
  await page.screenshot({ path: 'test-results/ui14-team.png', fullPage: true })

  // A manager sees the team, but cannot touch an owner and has no log.
  await joining.goto('/team')
  const boss = joining.getByRole('row').filter({ hasText: account.email })
  await expect(boss.getByRole('button')).toHaveCount(0)
  await expect(joining.getByRole('heading', { name: 'Latest activity' })).toHaveCount(0)
  await expect(joining.getByLabel('Role', { exact: true }).getByRole('option')).toHaveText(['Staff', 'Manager'])

  await log.getByLabel('Show').selectOption('invite_sent')
  await expect(log.getByRole('listitem')).toHaveCount(2)
  await log.getByLabel('by').selectOption(jo.email)
  await expect(log.getByText('Nothing like this happened yet.')).toBeVisible()
  await log.getByLabel('Show').selectOption('')
  await expect(log.getByRole('listitem')).toHaveText([/joined as staff/])

  await row.getByRole('button', { name: `Remove ${jo.email}` }).click()
  await expect(page.getByRole('dialog', { name: `Remove ${jo.email}?` })).toBeVisible()
  await page.getByRole('dialog').getByRole('button', { name: 'Remove', exact: true }).click()
  await expect(row).toHaveCount(0)
  await theirs.close()
})

test('the activity log goes on with older entries', async ({ page, account }) => {
  for (let i = 0; i < 21; i++) {
    const email = `person${i}.${account.email}`
    const sent = await page.request.post('/api/team/invites', { data: { email, role: 'staff' } })
    expect(sent.ok()).toBe(true)
  }
  await page.goto('/team')
  const log = page.getByRole('region', { name: 'Latest activity' })
  await expect(log.getByRole('listitem')).toHaveCount(20)
  await log.getByRole('button', { name: 'Show older' }).click()
  await expect(log.getByRole('listitem')).toHaveCount(22)
  await expect(log.getByRole('listitem').last()).toContainText('created the company')
  await expect(log.getByRole('button', { name: 'Show older' })).toHaveCount(0)
})
