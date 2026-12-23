import { expect, test } from '@playwright/test'

import { firstSignIn, listening, openMember, seed } from './helpers.ts'

const FRIEND = 'e2e-friend@example.com'
// By role: once a value is saved, a "Reset Account equity" button carries the name too.
const EQUITY = { name: 'Account equity' }

test('two members, from invitation to removal', async ({ browser }) => {
  const admin = seed<{ email: string; password: string }>('prepare')
  const mine = await openMember(browser)
  const theirs = await openMember(browser)
  const friendsPlan = theirs.page.getByRole('article', { name: 'Long · Wave 3 after wave 2 · 1h' })
  let oneTime = ''
  let friendId = ''

  await test.step('the admin signs in for the first time', async () => {
    await firstSignIn(mine.page, admin.email, admin.password, 'e2e-admin-password-1')
  })

  await test.step('the admin invites a friend', async () => {
    await mine.page.goto('/settings/members')
    await mine.page.getByRole('button', { name: 'Invite member' }).click()
    await mine.page.getByRole('textbox', { name: 'Email' }).fill(FRIEND)
    await mine.page.getByRole('button', { name: 'Create invitation' }).click()
    const shown = mine.page.getByLabel(`One-time password for ${FRIEND}`)
    await expect(shown).toHaveValue(/.{12,}/)
    oneTime = await shown.inputValue()
    await mine.page.getByRole('button', { name: 'Done' }).click()
  })

  await test.step('the friend signs in for the first time', async () => {
    await firstSignIn(theirs.page, FRIEND, oneTime, 'e2e-friend-password-1')
  })

  await test.step("the friend's equity is kept, and is nobody else's", async () => {
    await theirs.page.goto('/settings/risk')
    await theirs.page.getByRole('textbox', EQUITY).fill('25000')
    await theirs.page.getByRole('button', { name: 'Save changes' }).click()
    await expect(theirs.page.getByText('Changes saved.').last()).toBeVisible()
    await theirs.page.reload()
    await expect(theirs.page.getByRole('textbox', EQUITY)).toHaveValue('25000')
    await mine.page.goto('/settings/risk')
    await expect(mine.page.getByRole('textbox', EQUITY)).toHaveValue('')
  })

  await test.step('a new plan reaches its member live, and nobody else', async () => {
    mine.frames.length = 0
    theirs.frames.length = 0
    await mine.page.goto('/plans')
    await theirs.page.goto('/plans')
    await listening(mine)
    await listening(theirs)
    await expect(friendsPlan).toHaveCount(0)
    const made = seed<{ plan_id: number; user_id: string }>('plan', '--email', FRIEND)
    friendId = made.user_id
    // The event itself arrived, and the list updated from it: no reload.
    await expect.poll(() => theirs.frames.some((f) => f.includes(friendId))).toBe(true)
    await expect(friendsPlan).toBeVisible()

    // Events arrive in order: once the admin has this later one, the friend's would be there.
    const { mark } = seed<{ mark: string }>('shared-event')
    await expect.poll(() => mine.frames.some((f) => f.includes(mark))).toBe(true)
    expect(mine.frames.filter((f) => f.includes(friendId))).toEqual([])
    await expect(mine.page.getByRole('article')).toHaveCount(0)
  })

  await test.step('the friend takes the plan and logs the exit', async () => {
    await friendsPlan.getByRole('button', { name: 'Mark as taken' }).click()
    const take = friendsPlan.getByRole('form', { name: 'Mark as taken' })
    await take.getByLabel('Fill price (perpetual)').fill('93450')
    await take.getByRole('button', { name: 'Save' }).click()
    await theirs.page.getByRole('radio', { name: 'Taken' }).click()
    await friendsPlan.getByRole('button', { name: 'Log the exit' }).click()
    const exit = friendsPlan.getByRole('form', { name: 'Log the exit' })
    await exit.getByLabel('Exit price (perpetual)').fill('95000')
    await exit.getByRole('button', { name: 'Save' }).click()

    await theirs.page.getByRole('radio', { name: 'Closed' }).click()
    await expect(friendsPlan.getByRole('button', { name: 'Journal (2)' })).toBeVisible()
    await theirs.page.reload()
    await expect(friendsPlan.getByText('Closed', { exact: true })).toBeVisible()
    await expect(friendsPlan.getByRole('button', { name: 'Journal (2)' })).toBeVisible()
  })

  await test.step('the admin removes the friend, and nothing of theirs is left', async () => {
    const before = seed<Record<string, number>>('rows', '--user-id', friendId)
    expect(before['public.journal']).toBe(2)
    await mine.page.goto('/settings/members')
    await mine.page.getByRole('button', { name: `Remove ${FRIEND}` }).click()
    await mine.page.getByRole('button', { name: 'Remove member' }).click()
    await expect(mine.page.getByText(FRIEND)).toHaveCount(0)

    await theirs.page.reload()
    await expect(theirs.page.getByRole('heading', { name: /Signed out|No access/ })).toBeVisible()
    const after = seed<Record<string, number>>('rows', '--user-id', friendId)
    expect(Object.entries(after).filter(([, count]) => count !== 0)).toEqual([])
  })
})
