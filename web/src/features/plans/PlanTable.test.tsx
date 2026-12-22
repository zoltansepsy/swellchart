import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PlanTable } from '@/features/plans/PlanTable'
import { instruments } from '@/test/fixtures'
import { fixturePlan } from '@/test/planFixtures'

afterEach(() => vi.useRealTimers())

describe('PlanTable', () => {
  it('counts the expiry down while the data does not change', () => {
    vi.useFakeTimers({ now: Date.parse('2026-12-21T15:00:00Z') })
    render(
      <PlanTable
        plans={[fixturePlan()]}
        selectedId={null}
        onSelect={() => {}}
        instruments={instruments}
      />,
    )
    expect(screen.getByRole('cell', { name: '18 bars' })).toBeInTheDocument()
    act(() => void vi.advanceTimersByTime(6 * 3_600_000))
    expect(screen.getByRole('cell', { name: '12 bars' })).toBeInTheDocument()
  })
})
