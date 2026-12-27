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
  it('does not call an untracked gap open', () => {
    show([fixtureGap({ tracked: false, age_seconds: 30 * 86_400 })])
    expect(screen.getByText(/Appeared 30 days ago\./)).toBeInTheDocument()
    expect(screen.queryByText(/Open for/)).toBeNull()
  })
})
