import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ConflictBanner } from '@/features/mtf/ConflictBanner'
import { mtfSummary } from '@/test/mtfFixtures'

describe('ConflictBanner', () => {
  it('says the timeframes agree when there is no conflict', () => {
    render(<ConflictBanner conflicts={[]} analysed onShow={vi.fn()} />)
    expect(screen.getByRole('status')).toHaveTextContent('Candle lengths agree')
  })

  it('names a conflict in words, and Show selects the higher count', async () => {
    const onShow = vi.fn()
    const [one] = mtfSummary({ conflicts: 1 }).conflicts
    render(<ConflictBanner conflicts={[one!]} analysed onShow={onShow} />)
    const banner = screen.getByRole('status')
    expect(banner).toHaveTextContent('Two candle lengths point different ways')
    expect(banner).toHaveTextContent('4h top count')
    await userEvent.click(
      within(banner).getByRole('button', { name: /show where 4h and 1h differ/i }),
    )
    expect(onShow).toHaveBeenCalledWith('scn-4h-1')
  })

  it('counts three conflicts and lists them all behind "+2 more"', async () => {
    const onShow = vi.fn()
    render(
      <ConflictBanner
        conflicts={mtfSummary({ conflicts: 3 }).conflicts}
        analysed
        onShow={onShow}
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent('3 pairs differ')
    await userEvent.click(screen.getByRole('button', { name: '+2 more' }))
    const list = await screen.findByRole('list')
    expect(within(list).getAllByRole('listitem')).toHaveLength(3)
    await userEvent.click(within(list).getByRole('button', { name: /1h and 15m/i }))
    expect(onShow).toHaveBeenCalledWith('scn-1h-1')
  })

  it('says when the instrument is not analysed', () => {
    render(<ConflictBanner conflicts={[]} analysed={false} onShow={vi.fn()} />)
    expect(screen.getByRole('status')).toHaveTextContent(/no wave counts/i)
  })
})
