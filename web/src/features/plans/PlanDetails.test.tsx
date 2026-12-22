import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PlanDetails } from '@/features/plans/PlanDetails'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { fixturePlan } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const show = (id: string) =>
  render(
    <Providers>
      <PlanDetails id={id} />
    </Providers>,
  )

describe('PlanDetails', () => {
  it('loads and shows the plan', async () => {
    fakeApi({ 'GET /plans/101': [200, fixturePlan()] })
    show('101')
    expect(screen.getByRole('status', { name: 'Loading trade plan' })).toBeInTheDocument()
    expect(await screen.findByRole('article')).toBeInTheDocument()
  })

  it('says a plan it cannot find is not found, and clears the selection', async () => {
    fakeApi({ 'GET /plans/7': [404, { detail: 'Plan not found' }] })
    useUi.getState().select({ kind: 'plan', id: '7' })
    show('7')
    expect(await screen.findByText('This plan was not found')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
    expect(useUi.getState().selection).toBeNull()
  })

  it('does not ask for an id that is not a number', () => {
    const calls = fakeApi({})
    show('plan-1')
    expect(screen.getByText('This plan was not found')).toBeInTheDocument()
    expect(calls).toEqual([])
  })

  it('offers a retry after an error', async () => {
    let fail = true
    fakeApi({
      'GET /plans/101': () => (fail ? [500, { detail: 'down' }] : [200, fixturePlan()]),
    })
    show('101')
    const retry = await screen.findByRole('button', { name: /try again|retry/i })
    fail = false
    await userEvent.click(retry)
    expect(await screen.findByRole('article')).toBeInTheDocument()
  })
})
