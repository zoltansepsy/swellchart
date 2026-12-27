import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { useUi } from '@/stores/ui'
import { ago, position, seedAccount } from '@/test/accountFixtures'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { PositionChip } from './PositionChip'

const by = (key: string) => instruments.find((i) => i.key === key)!

beforeEach(resetStores)

function mount(key: string, seed: Parameters<typeof seedAccount>[1]) {
  render(
    <Providers seed={(c) => seedAccount(c, seed)}>
      <PositionChip instrument={by(key)} />
    </Providers>,
  )
}

const one = { positions: [position()] }

describe('PositionChip', () => {
  it('names the position on another chart of its coin, and leads to it', async () => {
    mount('BTCUSDT@binance-spot', one)
    const chip = await screen.findByRole('button', {
      name: 'Bybit perpetual: long 0.12 BTC at 101,250.0. Show it on its chart',
    })
    await userEvent.click(chip)
    expect(useUi.getState().instrument).toBe('BTCUSDT@bybit-perp')
  })

  it('counts two, and says when old positions were read', async () => {
    mount('BTC@cme-continuous', {
      positions: [
        position({ position_idx: 1, read_at: ago(3600_000) }),
        position({ position_idx: 2, side: 'short', read_at: ago(3600_000) }),
      ],
    })
    expect(await screen.findByRole('button')).toHaveTextContent(
      /^Bybit perpetual: 2 positions · as of \d+ \w+ \d\d:\d\d$/,
    )
  })

  it('does not offer to switch to a market that is not watched', async () => {
    mount('BTCUSDT@binance-spot', {
      positions: [position({ instrument: 'BTCUSDC@bybit-perp', symbol: 'BTCUSDC' })],
    })
    expect(await screen.findByText(/^Bybit perpetual: long/)).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it.each(['BTCUSDT@bybit-perp', 'ES@cme-continuous'])('shows nothing on %s', (key) => {
    mount(key, one)
    expect(screen.queryByRole('button')).toBeNull()
  })
})
