import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useFolds } from '@/components/foldStore'
import { PlanCard } from '@/features/plans/PlanCard'
import { resetStores } from '@/test/fixtures'
import { figuresOf, PLAN_CASES, seedCase } from '@/test/planCases'
import before from '@/test/planFiguresOld.json'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

const NOW = Date.parse('2026-12-21T15:00:00Z')
const old: Record<string, string[]> = before

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] })
  resetStores()
})
afterEach(() => vi.useRealTimers())

/** `planFiguresOld.json` holds what the card showed before it was rebuilt, on the same data. */
describe('the figures of a plan card', () => {
  it('are compared for every case', () => {
    expect(Object.keys(old).sort()).toEqual(Object.keys(PLAN_CASES).sort())
  })

  it.each(Object.keys(PLAN_CASES))('%s: the same as before, with the same rounding', (name) => {
    const c = PLAN_CASES[name]!()
    render(
      <Providers seed={(q) => seedCase(q, c)}>
        <PlanCard plan={c.plan} variant="list" now={NOW} />
      </Providers>,
    )
    act(() => useFolds.setState({ 'plan-manage': true }))
    const now = figuresOf(screen.getByRole('article'))
    expect({
      gone: old[name]!.filter((f) => !now.includes(f)),
      added: now.filter((f) => !old[name]!.includes(f)),
    }).toEqual({ gone: [], added: [] })
  })
})
