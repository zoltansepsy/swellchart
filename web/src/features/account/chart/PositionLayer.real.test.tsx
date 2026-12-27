import type { QueryClient } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { ChartMarks } from '@/features/chart/overlays/ChartMarks'
import { ChartContext } from '@/features/chart/overlays/context'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'
import { ago, connected, notConnected, position, seedAccount } from '@/test/accountFixtures'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { setViewport } from '@/test/media'
import { realChart, stubCanvas } from '@/test/realChart'
import { PositionLayer } from './PositionLayer'

const PERP = instruments.find((i) => i.key === 'BTCUSDT@bybit-perp')!
const SPOT = instruments.find((i) => i.key === 'BTCUSDT@binance-spot')!
const CME = instruments.find((i) => i.key === 'BTC@cme-continuous')!
const ES = instruments.find((i) => i.key === 'ES@cme-continuous')!
const bars = fixtureBars({ count: 300, tf: '1h' })

let cleanup = () => {}
// The card loads with the first mark asked about: here before the tests ask.
beforeAll(async () => {
  await import('@/features/chart/overlays/ChartHint')
})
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
  const drawn = vi.spyOn(chart.controller.labels, 'setLevels')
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
        <ChartMarks />
      </ChartContext>
    </Providers>,
  )
  const clickAt = (point: { x: number; y: number }, id: string | undefined) =>
    act(() => clicks.forEach((h) => h({ point, hoveredObjectId: id } as never)))
  cleanup = () => {
    view.unmount()
    chart.destroy()
  }
  return {
    client,
    drawn,
    chart,
    labels: () => drawn.mock.lastCall?.[1].map((l) => l.text) ?? [],
    tones: () => new Set(drawn.mock.lastCall?.[1].map((l) => l.tone)),
    click: (id: string | undefined) => clickAt({ x: 100, y: 50 }, id),
    clickAt,
  }
}

const held = (changes: Parameters<typeof position>[0] = {}) => ({ positions: [position(changes)] })

describe('PositionLayer', () => {
  it('draws the position on its perpetual', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    expect(m.labels()[0]).toBe('Your entry, long 0.12 BTC')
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

  // Old by the positions' own read, not by the account's last full sync.
  it('turns grey when the positions were read long ago', async () => {
    const m = mount(PERP, held({ read_at: ago(3600_000) }))
    await act(async () => {})
    expect(m.tones()).toEqual(new Set(['muted']))
    expect(m.labels()[0]).toContain('· as of ')
  })

  it('keeps fresh positions in colour while the rest of the sync fails', async () => {
    const account = connected({ status: 'failing', stale: true, last_sync_at: ago(3 * 3600_000) })
    const m = mount(PERP, { ...held({ read_at: ago(20_000) }), account })
    await act(async () => {})
    expect(m.tones()).not.toContain('muted')
    expect(m.labels()[0]).not.toContain('as of')
  })

  it('turns grey when the request keeps failing and the answer held grows old', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.stubGlobal('fetch', async () => new Response('{}', { status: 500 }))
    const m = mount(PERP, held({ read_at: ago(60_000) }))
    await act(async () => {})
    expect(m.tones()).not.toContain('muted')
    await act(async () => {
      await m.client.refetchQueries({ queryKey: accountKeys.positions })
      vi.advanceTimersByTime(3600_000)
    })
    expect(m.tones()).toEqual(new Set(['muted']))
    vi.useRealTimers()
    vi.unstubAllGlobals()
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
    expect(await screen.findByTestId('chart-hint')).toHaveTextContent('Bybit position · Stop')
    m.click(undefined)
    expect(screen.queryByTestId('chart-hint')).toBeNull()
  })

  /** A click on the drawn stop's line, 2 px off, after a press by that kind of pointer. */
  async function clickByStop(pointerType: string, hovered: string | undefined, away = 2) {
    const m = mount(
      PERP,
      held({ exits: [{ kind: 'stop', price: 98_000, qty: null, source: 'position' }] }),
    )
    await act(async () => {})
    m.chart.context.controller.labels.updateAllViews()
    const y = m.chart.context.controller.candles.priceToCoordinate(98_000)!
    const press = new MouseEvent('pointerdown', { bubbles: true })
    Object.defineProperty(press, 'pointerType', { value: pointerType })
    act(() => void m.chart.context.controller.chart.chartElement().dispatchEvent(press))
    m.clickAt({ x: 100, y: y + away }, hovered)
    await act(async () => {})
    return screen.queryByTestId('chart-hint')
  }

  it("opens no card for a mouse click on another overlay's line beside the stop", async () => {
    expect(await clickByStop('mouse', 'plan:1:stop')).toBeNull()
  })

  it('asks the lines themselves for a tap, whatever is still hovered', async () => {
    expect(await clickByStop('touch', 'plan:1:stop')).toHaveTextContent('Bybit position · Stop')
  })

  it('ignores a line left hovered when the tap is on empty space', async () => {
    expect(await clickByStop('touch', 'pos:BTCUSDT:0:stop0', 40)).toBeNull()
  })

  it('closes a pinned card when the chart is dragged or wheeled', async () => {
    const m = mount(PERP, held())
    await act(async () => {})
    const element = m.chart.context.controller.chart.chartElement()
    const pointer = (type: string, x: number) =>
      act(() => {
        const e = new MouseEvent(type, { clientX: x, clientY: 10, buttons: 1, bubbles: true })
        element.dispatchEvent(e)
      })
    m.click('pos:BTCUSDT:0:stop0')
    await screen.findByTestId('chart-hint')
    pointer('pointerdown', 100)
    pointer('pointermove', 103)
    expect(screen.getByTestId('chart-hint')).toBeInTheDocument()
    pointer('pointermove', 140)
    expect(screen.queryByTestId('chart-hint')).toBeNull()
    m.click('pos:BTCUSDT:0:stop0')
    act(() => void element.dispatchEvent(new WheelEvent('wheel', { bubbles: true })))
    expect(screen.queryByTestId('chart-hint')).toBeNull()
  })

  it('shows every warning in the short card on a phone', async () => {
    setViewport({ width: 360, height: 780, coarse: true })
    const m = mount(PERP, { positions: [position({ exits: [] })] })
    await act(async () => {})
    m.click('pos:BTCUSDT:0:entry0')
    const hint = await screen.findByTestId('chart-hint')
    expect(hint).toHaveTextContent('No stop on this position.')
    expect(hint).toHaveTextContent('Details')
    setViewport({ width: 1280, height: 800, coarse: false })
  })
})
