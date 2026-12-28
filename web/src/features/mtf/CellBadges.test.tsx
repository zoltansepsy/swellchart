import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { CellBadges } from '@/features/mtf/CellBadges'
import { cellScenarios } from '@/features/mtf/summary'
import { mtfSummary } from '@/test/mtfFixtures'

const summary = mtfSummary({ conflicts: 1, focus: 'scn-4h-2' })
const counts = (tf: Parameters<typeof cellScenarios>[1]) => cellScenarios(summary, tf, null)

describe('CellBadges', () => {
  it('marks the main timeframe with the word Main', () => {
    render(<CellBadges tf="1d" main counts={counts('1d')} replayTime={null} />)
    expect(screen.getByText('Main')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('lets another timeframe become the main one', async () => {
    const onMakeMain = vi.fn()
    render(
      <CellBadges
        tf="4h"
        main={false}
        counts={counts('4h')}
        replayTime={null}
        onMakeMain={onMakeMain}
      />,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Make 4h the main timeframe' }))
    expect(onMakeMain).toHaveBeenCalled()
  })

  it('shows the next move and the conflict in words, with a full label', () => {
    render(<CellBadges tf="1h" main={false} counts={counts('1h')} replayTime={null} />)
    expect(screen.getByText(/^Next move/)).toHaveTextContent(/up|down/)
    // The words are in the text itself, for screen readers; the short form is hidden from them.
    const words = screen.getByText('1h expects up; 4h expects down')
    expect(words).toHaveClass('sr-only')
    expect(screen.getByText('Disagrees with 4h')).toHaveAttribute('aria-hidden', 'true')
  })

  it('says when the timeframe is not in the highlighted tree', () => {
    render(<CellBadges tf="1w" main={false} counts={counts('1w')} replayTime={null} />)
    expect(screen.getByText('Not in this tree')).toBeInTheDocument()
  })

  it('says when the timeframe is not analysed', () => {
    render(<CellBadges tf="1w" main={false} counts={null} replayTime={null} />)
    expect(screen.getByText('Not analysed')).toBeInTheDocument()
  })

  it('labels counts older than the replay time', () => {
    const c = counts('4h')!
    render(
      <CellBadges
        tf="4h"
        main={false}
        counts={{ ...c, asOf: '2026-12-21T08:00:00Z' }}
        replayTime={Date.parse('2026-12-21T14:00:00Z') / 1000}
      />,
    )
    expect(screen.getByText(/Counts as of Mon 21 Dec 2026 08:00 UTC/)).toBeInTheDocument()
  })
})
