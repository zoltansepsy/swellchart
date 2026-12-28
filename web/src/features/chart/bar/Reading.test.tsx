import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createStore } from 'zustand'

import { CompactCellReading } from './Reading'

const DAY = Date.UTC(2026, 0, 5) / 1000

const snapshot = {
  bar: { time: DAY, open: 100, high: 104, low: 99, close: 102, volume: 5, spike: true },
  prevClose: 100,
  rsi: null,
  macd: null,
}
const store = createStore<{
  latest: typeof snapshot
  crosshair: typeof snapshot | null
  crosshairPrice: number | null
}>(() => ({ latest: snapshot, crosshair: null, crosshairPrice: null }))

let root: HTMLDivElement
let width: number
const setNamed = vi.fn()
const setReserved = vi.fn()
const controller = {
  chart: {
    chartElement: () => {
      const el = root.firstElementChild as HTMLElement
      Object.defineProperty(el, 'clientWidth', { get: () => width, configurable: true })
      return el
    },
    paneSize: () => ({ width: 300, height: 200 }),
    priceScale: () => ({ width: () => 60 }),
  },
  labels: { setNamed, setReserved, room: 80 },
  widest: () => ({ high: 104, spike: true }),
}
const chart = { store, controller, decimals: 2, timeframe: '1d', readoutSlots: {} }

vi.mock('@/features/chart/overlays/hooks', () => ({
  useChart: () => chart,
  useRegistry: () =>
    new Map(
      [
        ['a', { slot: 'invalidation', price: 90 }],
        ['b', { slot: 'target', price: 110 }],
        ['c', { slot: 'gap', price: 80 }],
      ].map(([id, l]) => {
        const { slot, price } = l as { slot: string; price: number }
        return [id, { slot, provider: () => ({ price }) }]
      }),
    ),
}))

beforeEach(() => {
  store.setState({ crosshair: null, crosshairPrice: null })
  width = 600
  root = document.createElement('div')
  root.dataset.chartReady = 'true'
  root.append(document.createElement('div'))
  document.body.replaceChildren(root)
})

function show() {
  const head = document.createElement('div')
  document.body.append(head)
  render(<CompactCellReading head={head} />)
  return head
}

const point = () => act(() => store.setState({ crosshair: snapshot, crosshairPrice: 100 }))

describe('CompactCellReading', () => {
  it('has date, close, change, the spike warning and two levels in the head', () => {
    const head = show()
    expect(head).toHaveTextContent('Close 102.00')
    expect(head).toHaveTextContent('Unconfirmed spike')
    expect(head).toHaveTextContent('Invalid 90.00')
    expect(head).toHaveTextContent('Target 110.00')
    expect(head).not.toHaveTextContent('Nearest gap')
    expect(head).not.toHaveTextContent('High')
    // The axis of a quiet chart boxes the levels the head names, and no other.
    expect(setNamed).toHaveBeenLastCalledWith([90, 110])
    expect(screen.queryByTestId('cell-pointer')).toBeNull()
  })

  it('lays the other figures over a wide chart while it is pointed at', () => {
    show()
    point()
    const box = screen.getByTestId('cell-pointer')
    expect(box).toHaveTextContent('Open 100.00')
    expect(box).toHaveTextContent('Pointer 100.00')
    // Its place is kept from the names, and it goes to the half away from the pointer.
    expect(setReserved).toHaveBeenLastCalledWith('pointer', [expect.anything()])
    expect(box.style.top).toBe('4px')
    fireEvent.pointerMove(root, { clientY: 20 })
    expect(screen.getByTestId('cell-pointer').style.top).toBe('168px')
    act(() => store.setState({ crosshair: null, crosshairPrice: null }))
    expect(setReserved).toHaveBeenLastCalledWith('pointer', [])
  })

  it('has a shorter box in a narrow chart, only where the pointer is, away from it', () => {
    width = 400
    show()
    // The crosshair follows from another chart.
    point()
    expect(screen.queryByTestId('cell-pointer')).toBeNull()
    fireEvent.pointerMove(root, { clientY: 20 })
    const box = screen.getByTestId('cell-pointer')
    expect(box).toHaveTextContent('High 104.00')
    expect(box).toHaveTextContent('below price')
    expect(box).not.toHaveTextContent('Open')
    expect(box.style.top).toBe('168px')
    fireEvent.pointerMove(root, { clientY: 180 })
    expect(screen.getByTestId('cell-pointer').style.top).toBe('4px')
    fireEvent.pointerLeave(root)
    expect(screen.queryByTestId('cell-pointer')).toBeNull()
    // The names get their place back.
    expect(setReserved).toHaveBeenLastCalledWith('pointer', [])
  })

  it('keeps to the high and the low where the plot is very narrow', () => {
    width = 300
    show()
    point()
    fireEvent.pointerMove(root, { clientY: 20 })
    const box = screen.getByTestId('cell-pointer')
    expect(box).toHaveTextContent('Low 99.00')
    expect(box).not.toHaveTextContent('Pointer')
  })
})
