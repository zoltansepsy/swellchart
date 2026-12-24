import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { useUi } from '@/stores/ui'
import { connected, position, seedAccount } from '@/test/accountFixtures'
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
      name: 'Bybit perpetual: long 0.12 BTC @ 101,250.0. Show it on its chart',
    })
    await userEvent.click(chip)
    expect(useUi.getState().instrument).toBe('BTCUSDT@bybit-perp')
  })

  it('counts two, and says when old positions were read', async () => {
    mount('BTC@cme-continuous', {
      account: connected({ stale: true }),
      positions: [position({ position_idx: 1 }), position({ position_idx: 2, side: 'short' })],
    })
    expect(await screen.findByRole('button')).toHaveTextContent(
      /^Bybit perpetual: 2 positions · as of \d+ \w+ \d\d:\d\d$/,
    )
  })

  it.each(['BTCUSDT@bybit-perp', 'ES@cme-continuous'])('shows nothing on %s', (key) => {
    mount(key, one)
    expect(screen.queryByRole('button')).toBeNull()
  })
})
