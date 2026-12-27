import { render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PlanCard } from '@/features/plans/PlanCard'
import { connected } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { PLAN_CASES, seedCase, type PlanCase } from '@/test/planCases'
import { fixturePlan } from '@/test/planFixtures'
import expected from '@/test/planPairs.json'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

const NOW = Date.parse('2026-12-21T15:00:00Z')

const CASES: Record<string, () => PlanCase> = {
  long: PLAN_CASES.proposed!,
  short: PLAN_CASES.short!,
  'with a position': PLAN_CASES.position!,
  'cross margin': PLAN_CASES.noStopCross!,
  'portfolio margin': () => ({
    plan: fixturePlan(),
    account: connected({ margin_mode: 'portfolio' }),
  }),
}

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] })
  resetStores()
})
afterEach(() => vi.useRealTimers())

/** Each name of a list with what stands under it: the value, then its note. */
const pairs = (list: Element) =>
  [...list.querySelectorAll(':scope > div')].map((row) =>
    [...row.querySelectorAll(':scope > dt, :scope > dd')].map((part) => part.textContent),
  )

/**
 * `PlanFigures.test.tsx` compares numbers without their names. This one holds each name to its
 * value, so that two figures cannot change places and a label cannot lose its "Plan".
 */
describe('the names and figures of a plan card', () => {
  it.each(Object.keys(CASES))('%s', (name) => {
    const c = CASES[name]!()
    render(
      <Providers seed={(q) => seedCase(q, c)}>
        <PlanCard plan={c.plan} variant="list" now={NOW} />
      </Providers>,
    )
    const listOf = (element: Element) => pairs(element.querySelector('dl')!)
    const position = screen.queryByRole('region', { name: 'Your position at Bybit' })
    const spot = screen.getByRole('button', { name: /^The same prices on/ }).parentElement!
    expect({
      plan: listOf(screen.getByRole('heading', { name: 'The plan' }).closest('section')!),
      position: position && listOf(position),
      spot: listOf(spot.parentElement!),
    }).toEqual((expected as unknown as Record<string, unknown>)[name])
  })
})
