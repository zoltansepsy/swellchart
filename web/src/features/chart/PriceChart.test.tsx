import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { PriceChart } from '@/features/chart/PriceChart'
import { createLiveTailStore } from '@/features/prices/liveTail'

const { act, registry } = vi.hoisted(() => {
  const empty = new Map()
  return {
    act: vi.fn(),
    registry: { set() {}, delete() {}, getSnapshot: () => empty, subscribe: () => () => {} },
  }
})

// The controller needs a canvas: replace it with a recorder. This test is about the key handler.
vi.mock('@/features/chart/controller', () => ({
  ChartController: class {
    chart = { panes: () => [] }
    candles = {}
    readoutSlots = registry
    summaryLines = registry
    act = act
    configure() {}
    setHasOlder() {}
    setPanes() {}
    setLogScale() {}
    labels = { setQuiet() {} }
    setData() {}
    applyColors() {}
    reapplyFont() {}
    clearCursor() {}
    destroy() {}
  },
}))
vi.mock('@/features/chart/overlays/PriceLevel', () => ({ PriceLevel: () => null }))
vi.mock('@/features/chart/overlays/ChartMarks', () => ({ ChartMarks: () => null }))
vi.mock('@/features/chart/colors', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/chart/colors')>()),
  readChartColors: () => ({ tone: () => '#000' }),
}))

beforeEach(() => act.mockClear())

function chart() {
  return render(
    <PriceChart
      name="BTCUSDT"
      decimals={2}
      tickSize={0.01}
      timeframe="1d"
      candles={{
        key: 'k',
        history: [],
        recent: [],
        hasOlder: false,
        loadOlder: vi.fn(),
        status: 'success',
      }}
      live={createLiveTailStore()}
      panes={{ volume: true, rsi: false, macd: false }}
      liveLabel="Prices update live."
    >
      <button>Inside</button>
    </PriceChart>,
  )
}

describe('PriceChart keyboard', () => {
  it('moves the cursor on arrows typed on the chart itself', () => {
    chart()
    fireEvent.keyDown(screen.getByRole('group', { name: /Price chart/ }), { key: 'ArrowRight' })
    expect(act).toHaveBeenCalledWith({ type: 'cursor', step: 1 })
  })

  it('ignores arrows typed in a control inside the chart', async () => {
    chart()
    fireEvent.keyDown(await screen.findByRole('button', { name: 'Inside' }), { key: 'ArrowRight' })
    expect(act).not.toHaveBeenCalled()
  })
})
