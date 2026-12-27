import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { GapTable } from '@/features/gaps/ledger/GapTable'
import { DEFAULT_SORT } from '@/features/gaps/ledger/model'
import { instruments } from '@/test/fixtures'
import { fixtureGap, ledgerGaps } from '@/test/gapFixtures'

function renderTable(over: Partial<React.ComponentProps<typeof GapTable>> = {}) {
  const onSort = vi.fn()
  const onSelect = vi.fn()
  render(
    <GapTable
      gaps={ledgerGaps().filter((g) => g.kind !== 'fvg')}
      kind="cme"
      density="comfortable"
      sort={DEFAULT_SORT}
      onSort={onSort}
      selectedId={null}
      onSelect={onSelect}
      instruments={instruments}
      caption="CME gaps"
      openOnly
      {...over}
    />,
  )
  return { onSort, onSelect }
}

describe('GapTable', () => {
  it('marks the sorted column and sorts on click', async () => {
    const { onSort } = renderTable()
    const date = screen.getByRole('columnheader', { name: /Date/ })
    expect(date).toHaveAttribute('aria-sort', 'descending')
    expect(screen.getByRole('columnheader', { name: /Market/ })).toHaveAttribute(
      'aria-sort',
      'none',
    )
    await userEvent.click(screen.getByRole('button', { name: 'Sort by away from price' }))
    expect(onSort).toHaveBeenCalledWith('distance')
  })

  it('selects a row from its button, and marks the selected one', async () => {
    const { onSelect } = renderTable({ selectedId: '24' })
    const rows = screen.getAllByRole('row')
    const selected = rows.find((r) => r.querySelector('[aria-current="true"]'))
    expect(selected).toBeDefined()
    await userEvent.click(
      within(selected!).getByRole('button', { name: /^BTC session gap up of / }),
    )
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 24 }))
  })

  it('shows the CME and spot columns for CME gaps, with ≈ and — cells', () => {
    renderTable({ gaps: [fixtureGap({ id: 1 }), fixtureGap({ id: 2, spot_equivalent: null })] })
    expect(screen.getByRole('columnheader', { name: /Fills\sat, spot/ })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: /Fills\sat, CME/ })).toBeInTheDocument()
    expect(screen.getByText('≈ 95,980')).toBeInTheDocument()
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
  })

  it('has no spot column for fair value gaps', () => {
    renderTable({ kind: 'fvg', gaps: ledgerGaps().filter((g) => g.kind === 'fvg') })
    expect(screen.queryByRole('columnheader', { name: /Fills\sat, spot/ })).toBeNull()
    expect(screen.getByRole('columnheader', { name: /Fills\sat/ })).toBeInTheDocument()
  })

  it('shows 100 rows, then 100 more on request', async () => {
    const many = Array.from({ length: 230 }, (_, i) => fixtureGap({ id: i + 1 }))
    renderTable({ gaps: many })
    expect(screen.getAllByRole('row')).toHaveLength(101)
    await userEvent.click(screen.getByRole('button', { name: 'Show 100 more' }))
    expect(screen.getAllByRole('row')).toHaveLength(201)
  })

  it('says untracked for a gap without fill state', () => {
    renderTable({ gaps: [fixtureGap({ tracked: false })] })
    expect(screen.getByText('Untracked')).toBeInTheDocument()
  })

  it('leaves out the time and the fill bar where the room is small', () => {
    renderTable({ narrow: true, gaps: [fixtureGap({ fill_pct: 0.5 })] })
    expect(document.querySelector('tbody td button span')).toBeNull()
    expect(document.querySelector('tbody [aria-hidden].rounded-full')).toBeNull()
  })

  it('heads the fair value gap column "Candle length", not "Kind of gap"', () => {
    renderTable({ kind: 'fvg', gaps: ledgerGaps().filter((g) => g.kind === 'fvg') })
    expect(screen.getByRole('button', { name: 'Sort by candle length' })).toBeInTheDocument()
    expect(screen.queryByText('Kind of gap')).toBeNull()
  })

  it('does not count an untracked gap as open for its age', () => {
    renderTable({ gaps: [fixtureGap({ tracked: false, age_seconds: 30 * 86_400 })] })
    expect(screen.getByRole('cell', { name: '30 d ago' })).toBeInTheDocument()
  })
})
