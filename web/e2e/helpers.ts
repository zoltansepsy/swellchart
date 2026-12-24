import { execFileSync } from 'node:child_process'

import { expect, type Browser, type Page } from '@playwright/test'

import { totp } from '../src/test/totp.ts'

/** The chart's live price streams: a run must not call an exchange, from the browser either. */
export const NO_EXCHANGES = [
  '--host-resolver-rules=MAP stream.bybit.com ~NOTFOUND, MAP data-stream.binance.vision ~NOTFOUND',
]

/** Runs a command of `backend/tests/e2e_seed.py` and returns what it printed. */
export function seed<T>(...args: string[]): T {
  const out = execFileSync('uv', ['run', 'python', '-m', 'tests.e2e_seed', ...args], {
    cwd: '../backend',
    encoding: 'utf8',
  })
  return JSON.parse(out.trim().split('\n').at(-1)!) as T
}

/** One member's browser: their page, and every Realtime frame it has received. */
export async function openMember(browser: Browser) {
  const context = await browser.newContext()
  const page = await context.newPage()
  const frames: string[] = []
  page.on('websocket', (socket) =>
    socket.on('framereceived', ({ payload }) => frames.push(payload.toString())),
  )
  return { context, page, frames }
}

export type Member = Awaited<ReturnType<typeof openMember>>

/** Waits until Realtime says it is following the database: events before that are not sent. */
export async function listening(member: Member) {
  await expect
    .poll(() => member.frames.some((f) => f.includes('Subscribed to PostgreSQL')))
    .toBe(true)
}

/** The first sign-in: the one-time password, an authenticator, and a password of one's own. */
export async function firstSignIn(page: Page, email: string, oneTime: string, password: string) {
  await page.goto('/sign-in')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(oneTime)
  await page.getByRole('button', { name: 'Continue' }).click()
  const secret = await page.getByText(/^[A-Z2-7]{16,}$/).textContent()
  await page.getByRole('textbox', { name: '6-digit code' }).fill(totp(secret!, Date.now()))
  await page.getByLabel('New password').fill(password)
  await page.getByLabel('Repeat it').fill(password)
  await page.getByRole('button', { name: 'Save password' }).click()
  // This screen shows under /chart itself, so wait for it to go: leaving early would stop the save.
  await expect(page.getByRole('heading', { name: 'Choose your password' })).toHaveCount(0)
  await expect(page).toHaveURL(/\/chart$/)
}
