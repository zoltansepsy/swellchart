import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { GapCards } from '@/features/gaps/ledger/GapCards'
import type { Gap } from '@/lib/gaps'
import { instruments } from '@/test/fixtures'
import { fixtureGap } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'

const show = (gaps: Gap[]) =>
  render(
    <Providers>
      <GapCards
        gaps={gaps}
        selectedId={null}
        onSelect={vi.fn()}
        instruments={instruments}
        asOf="2026-12-22T00:00:00Z"
      />
    </Providers>,
  )

describe('GapCards', () => {
  it('says above or below in words next to the distance', () => {
    show([
      fixtureGap({ id: 1, distance_pct: -0.0124 }),
      fixtureGap({ id: 2, distance_pct: 0.0042 }),
    ])
    const values = screen.getAllByRole('definition').map((d) => d.textContent)
    expect(values).toContain('1.24% below price')
    expect(values).toContain('0.42% above price')
    expect(screen.getByText(/1\.24%/).querySelector('.sr-only')).toHaveTextContent(/^price$/)
  })

  it('describes each title button with its own sentence and figures', () => {
    show([fixtureGap({ id: 1, fill_target: 90_000 }), fixtureGap({ id: 2, fill_target: 80_000 })])
    const [first, second] = screen.getAllByRole('button')
    expect(first).toHaveAccessibleDescription(/90,000/)
    expect(first).toHaveAccessibleDescription(/Gap (up|down)/)
    expect(second).toHaveAccessibleDescription(/80,000/)
  })

  it('does not call an untracked gap open', () => {
    show([fixtureGap({ tracked: false, age_seconds: 30 * 86_400 })])
    expect(screen.getByText(/Appeared 30 days ago\./)).toBeInTheDocument()
    expect(screen.queryByText(/Open for/)).toBeNull()
  })
})
