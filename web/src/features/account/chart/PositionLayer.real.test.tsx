import type { QueryClient } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { ChartContext } from '@/features/chart/overlays/context'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'
import { connected, notConnected, position, seedAccount } from '@/test/accountFixtures'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { realChart, stubCanvas } from '@/test/realChart'
import { PositionLayer } from './PositionLayer'
import { PositionPrimitive } from './PositionPrimitive'

const PERP = instruments.find((i) => i.key === 'BTCUSDT@bybit-perp')!
const SPOT = instruments.find((i) => i.key === 'BTCUSDT@binance-spot')!
const CME = instruments.find((i) => i.key === 'BTC@cme-continuous')!
const ES = instruments.find((i) => i.key === 'ES@cme-continuous')!
const bars = fixtureBars({ count: 300, tf: '1h' })

let cleanup = () => {}
beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

type Click = (param: never) => void

function mount(instrument: Instrument = PERP, seed: Parameters<typeof seedAccount>[1] = {}) {
  const chart = realChart('1h', bars)
  const clicks = new Set<Click>()
  vi.spyOn(chart.controller.chart, 'subscribeClick').mockImplementation(
    (h) => void clicks.add(h as never),
  )
  vi.spyOn(chart.controller.chart, 'unsubscribeClick').mockImplementation(
    (h) => void clicks.delete(h as never),
  )
  const drawn = vi.spyOn(PositionPrimitive.prototype, 'setDrawing')
  const attach = vi.spyOn(chart.controller.candles, 'attachPrimitive')
  let client!: QueryClient
  const view = render(
    <Providers
      seed={(c) => {
        client = c
        seedAccount(c, seed)
      }}
    >
      <ChartContext value={chart.context}>
        <PositionLayer instrument={instrument} />
      </ChartContext>
    </Providers>,
  )
  cleanup = () => {
    view.unmount()
    chart.destroy()
  }
  return {
    client,
    drawn,
    attach,
    chart,
    labels: () => drawn.mock.lastCall?.[0]?.lines.map((l) => l.label) ?? [],
    tones: () => new Set(drawn.mock.lastCall?.[0]?.lines.map((l) => l.tone)),
    click: (id: string | undefined) =>
      act(() =>
        clicks.forEach((h) => h({ point: { x: 100, y: 50 }, hoveredObjectId: id } as never)),
      ),
  }
}

const held = (changes: Parameters<typeof position>[0] = {}) => ({ positions: [position(changes)] })

describe('PositionLayer', () => {
  it('draws the position on its perpetual', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    expect(m.labels()[0]).toBe('Bybit long 0.12 BTC')
    expect(m.chart.context.summaryLines.getSnapshot().get('positions')).toContain(
      'Bybit position: long',
    )
  })

  it.each([SPOT, CME, ES])('draws nothing on $key', async (instrument) => {
    const m = mount(instrument, held())
    await act(async () => {})
    expect(m.drawn).not.toHaveBeenCalled()
  })

  it.each([
    ['not connected', { account: notConnected }],
    ['never fully read', { account: connected({ last_sync_at: null }) }],
  ])('draws nothing when %s', async (_, seed) => {
    const m = mount(PERP, { ...held(), ...seed })
    await act(async () => {})
    expect(m.drawn).not.toHaveBeenCalled()
  })

  it('redraws for a moved stop, not for a new price, result or read time', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    const count = m.drawn.mock.calls.length
    const set = async (changes: Parameters<typeof position>[0]) => {
      await act(async () => {
        m.client.setQueryData(accountKeys.positions, held(changes))
        // The query cache tells its observers in a later task.
        await new Promise((resolve) => setTimeout(resolve, 10))
      })
    }
    await set({ mark_price: 99_000, unrealised_pnl: -200, read_at: new Date().toISOString() })
    expect(m.drawn.mock.calls.length).toBe(count)
    await set({ exits: [{ kind: 'stop', price: 97_000, qty: null, source: 'position' }] })
    expect(m.drawn.mock.calls.length).toBe(count + 1)
  })

  it('turns grey when the account grows old', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    await act(async () => {
      m.client.setQueryData(accountKeys.status, connected({ stale: true }))
    })
    await vi.waitFor(() => expect(m.tones()).toEqual(new Set(['muted'])))
    expect(m.labels()[0]).toContain('· as of ')
  })

  it('hides everything with the switch', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    act(() => useUi.getState().togglePositions())
    expect(m.chart.context.summaryLines.getSnapshot().get('positions')).toBeUndefined()
  })

  it('pins the card at a tapped line until the next tap elsewhere', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    m.click('pos:BTCUSDT:0:stop0')
    expect(screen.getByTestId('position-card')).toHaveTextContent('Bybit position · Stop')
    m.click(undefined)
    expect(screen.queryByTestId('position-card')).toBeNull()
  })
})
