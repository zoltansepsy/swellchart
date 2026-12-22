import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { PlanListPanel } from '@/features/plans/PlanListPanel'
import { planKeys } from '@/features/plans/api'
import { resetStores } from '@/test/fixtures'
import { seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)

describe('PlanListPanel', () => {
  it('lists the open plans and selects a row', async () => {
    render(
      <Providers seed={seedPlanQueries}>
        <PlanListPanel />
      </Providers>,
    )
    expect(screen.getByRole('table', { name: 'Trade plans, 2 shown' })).toBeInTheDocument()
    const row = screen.getByRole('button', { name: 'Long · Wave 3 after wave 2 · 1h' })
    expect(row).not.toHaveAttribute('aria-current')
    await userEvent.click(row)
    expect(useUi.getState().selection).toEqual({ kind: 'plan', id: '101' })
    expect(row).toHaveAttribute('aria-current', 'true')
    expect(screen.getByRole('link', { name: 'Open the Plans screen' })).toHaveAttribute(
      'href',
      '/plans',
    )
  })

  it('has its own filter, and stores the plan it selects', async () => {
    let stored: unknown
    render(
      <Providers
        path="/chart"
        seed={(c) => {
          seedPlanQueries(c)
          c.removeQueries({ queryKey: planKeys.one('103') })
          c.getQueryCache().subscribe(() => {
            stored = c.getQueryData(planKeys.one('103'))
          })
        }}
      >
        <PlanListPanel />
      </Providers>,
    )
    await userEvent.click(screen.getByRole('combobox', { name: 'Status' }))
    await userEvent.click(screen.getByRole('option', { name: 'Taken' }))
    expect(screen.getByRole('table', { name: 'Trade plans, 1 shown' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /^Long/ }))
    expect(stored).toMatchObject({ id: 103 })
  })
})
