import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartMarks, HOVER_DELAY } from '@/features/chart/overlays/ChartMarks'
import { useChartList } from '@/stores/chartList'
import { ChartContext } from '@/features/chart/overlays/context'
import type { MarkSource } from '@/features/chart/overlays/marks'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { setViewport } from '@/test/media'
import { realChart, stubCanvas } from '@/test/realChart'

beforeAll(async () => {
  // Both load on first use; loaded here, so that no test waits for them.
  await import('@/features/chart/overlays/ChartHint')
  await import('@/features/chart/overlays/ChartList')
})

let cleanup = () => {}
beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  cleanup = () => {}
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const gap: MarkSource = {
  group: 'Gaps',
  card: (id) => (id === 'gap:1' ? { name: 'CME gap 17 Dec', lines: ['49% filled'] } : null),
  list: () => [{ id: 'gap:1', price: 100 }],
}

function mount(source = gap) {
  const chart = realChart('1h', fixtureBars({ count: 100, tf: '1h' }))
  chart.context.marks.set('gaps', source)
  const handlers = new Set<(param: never) => void>()
  vi.spyOn(chart.controller.chart, 'subscribeClick').mockImplementation(
    (handler) => void handlers.add(handler as never),
  )
  const view = render(
    <Providers>
      <ChartContext value={chart.context}>
        <ChartMarks />
      </ChartContext>
    </Providers>,
  )
  cleanup = () => {
    view.unmount()
    chart.destroy()
  }
  const hover = (id: string | null) =>
    act(() => chart.store.setState({ hovered: id === null ? null : { id, x: 50, y: 60 } }))
  const click = (id: string) =>
    act(() => handlers.forEach((h) => h({ point: { x: 5, y: 5 }, hoveredObjectId: id } as never)))
  const clickAt = (point: { x: number; y: number }) =>
    act(() => handlers.forEach((h) => h({ point } as never)))
  return { chart, hover, click, clickAt }
}

describe('a tap on a phone', () => {
  /** A finger on a level with details of its own, drawn by the real layout. */
  async function tap() {
    setViewport({ width: 360, height: 780, coarse: true })
    const select = vi.fn()
    const made = mount({ ...gap, opens: () => true, select })
    const { controller } = made.chart
    const price = controller.lastClose!
    controller.labels.setLevels('gaps', [
      { id: 'gap:1', kind: 'gap', price, text: 'Gap', short: 'Gap', tone: 'gap-cme', rank: 12 },
    ])
    await act(async () => {})
    controller.labels.updateAllViews()
    const y = controller.candles.priceToCoordinate(price)!
    const x = controller.chart.timeScale().width() - 12
    const press = new MouseEvent('pointerdown', { bubbles: true })
    Object.defineProperty(press, 'pointerType', { value: 'touch' })
    act(() => void controller.chart.chartElement().dispatchEvent(press))
    made.clickAt({ x, y })
    return select
  }

  it('shows the warnings of a mark without details of its own in the sheet too', async () => {
    setViewport({ width: 360, height: 780, coarse: true })
    const made = mount({
      ...gap,
      card: () => ({ name: 'Your entry', warnings: ['No stop on this position.'], lines: [] }),
    })
    made.click('gap:1')
    const card = await screen.findByTestId('chart-hint')
    fireEvent.click(within(card).getByRole('button', { name: 'Details' }))
    const sheet = await screen.findByRole('dialog', { name: 'Your entry' })
    expect(within(sheet).getByText('No stop on this position.')).toBeInTheDocument()
  })

  it('shows the card first, and the details only from "Details"', async () => {
    const select = await tap()
    const card = await screen.findByTestId('chart-hint')
    expect(card).toHaveTextContent('CME gap 17 Dec')
    expect(select).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Details' }))
    expect(select).toHaveBeenCalledWith('gap:1')
    expect(screen.queryByTestId('chart-hint')).toBeNull()
    setViewport({ width: 1280, height: 800, coarse: false })
  })
})

describe('ChartMarks', () => {
  it('opens the card of the mark the pointer rests on, and closes it when it leaves', async () => {
    const { hover } = mount()
    vi.useFakeTimers()
    hover('gap:1')
    expect(screen.queryByTestId('chart-hint')).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(HOVER_DELAY))
    expect(screen.getByTestId('chart-hint')).toHaveTextContent('CME gap 17 Dec49% filled')
    hover(null)
    expect(screen.queryByTestId('chart-hint')).toBeNull()
  })

  it('has no card for a mark no layer knows', async () => {
    const { hover } = mount()
    vi.useFakeTimers()
    hover('other:1')
    await act(() => vi.advanceTimersByTimeAsync(HOVER_DELAY))
    expect(screen.queryByTestId('chart-hint')).toBeNull()
  })

  it('pins the card of a clicked mark', async () => {
    const { click } = mount()
    click('gap:1')
    expect(await screen.findByTestId('chart-hint')).toHaveTextContent('CME gap 17 Dec')
    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByTestId('chart-hint')).toBeNull()
  })

  it('pins none where the click opens the mark’s details', () => {
    const { click } = mount({ ...gap, opens: () => true })
    click('gap:1')
    expect(screen.queryByTestId('chart-hint')).toBeNull()
  })

  it('lists what is on the chart, by button and when asked from Layers', async () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: 'What is on the chart now' }))
    const list = await screen.findByRole('dialog', { name: 'What is on the chart now' })
    expect(list).toHaveTextContent('Gaps')
    expect(list).toHaveTextContent('CME gap 17 Dec')
    expect(list).toHaveTextContent('Level 100.00')
    fireEvent.keyDown(list, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    act(() => useChartList.getState().ask())
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('lists the distance without a sign, and ≈ before a converted price', async () => {
    const price = (p: number) => [{ id: 'gap:1', price: p, approximate: true }]
    const { chart } = mount({ ...gap, list: () => price(chart.controller.lastClose! * 1.02) })
    fireEvent.click(screen.getByRole('button', { name: 'What is on the chart now' }))
    const list = await screen.findByRole('dialog')
    expect(list).toHaveTextContent(/Level ≈ [\d,.]+ · 2\.0% above the price/)
  })

  it('moves the keyboard into the chosen card, and Esc brings it back to the entry', async () => {
    mount()
    fireEvent.click(screen.getByRole('button', { name: 'What is on the chart now' }))
    const list = await screen.findByRole('dialog')
    fireEvent.click(within(list).getByRole('button', { name: /CME gap/ }))
    const card = await screen.findByTestId('chart-hint')
    await waitFor(() => expect(card).toHaveFocus())
    expect(card).toHaveAccessibleName('CME gap 17 Dec')
    expect(card).toHaveAccessibleDescription(/49% filled/)
    fireEvent.keyDown(card, { key: 'Escape' })
    const again = await screen.findByRole('dialog', { name: 'What is on the chart now' })
    await waitFor(() =>
      expect(within(again).getByRole('button', { name: /CME gap/ })).toHaveFocus(),
    )
  })

  it('marks the entry whose name has no room on the chart', async () => {
    const { chart } = mount()
    const { controller } = chart
    // Far more names at one price than a pane holds: the real layout leaves some out.
    const spots = Array.from({ length: 3 }, (_, i) => ({
      id: i === 0 ? 'gap:1' : `other:${i}`,
      text: 'A name',
      tone: 'gap-cme' as const,
      rank: 20 - i,
      // One place for all three: the best ranked takes it.
      places: () => [{ x: 100, y: 100 }],
    }))
    controller.labels.setSpots('gaps', spots)
    await act(async () => {})
    act(() => controller.labels.updateAllViews())
    await act(async () => {})
    fireEvent.click(screen.getByRole('button', { name: 'What is on the chart now' }))
    const list = await screen.findByRole('dialog')
    expect(within(list).getByRole('button', { name: /CME gap/ })).toHaveTextContent(
      'No room on the chart',
    )
  })

  it('says how many labels had no room, and opens the list from there', async () => {
    const { chart } = mount()
    const { labels } = chart.controller
    vi.spyOn(labels, 'moreBox', 'get').mockReturnValue({ x: 8, y: 500, w: 90, h: 20 })
    // The layout reports what it dropped; here it is told.
    const lost = ['a', 'b'].map((id) => ({ id }))
    await act(async () => (labels as unknown as { report: (l: unknown) => void }).report(lost))
    fireEvent.click(await screen.findByRole('button', { name: '+2 more labels' }))
    expect(await screen.findByRole('dialog')).toHaveTextContent('CME gap 17 Dec')
  })
})
