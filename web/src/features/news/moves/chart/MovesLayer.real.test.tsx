import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartContext } from '@/features/chart/overlays/context'
import { useGapNotice } from '@/features/gaps/notice'
import { groupId, markText, moveSpots, spanOf } from '@/features/news/moves/chart/marks'
import { MovesLayer } from '@/features/news/moves/chart/MovesLayer'
import { MovesPrimitive } from '@/features/news/moves/chart/MovesPrimitive'
import { useMoveFocus } from '@/features/news/moves/focus'
import type { Timeframe } from '@/lib/contract'
import type { PriceMove } from '@/lib/moves'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { move, movesPage } from '@/test/moveFixtures'
import { Providers } from '@/test/Providers'
import { realChart, stubCanvas } from '@/test/realChart'

const AS_OF = '2026-12-21T15:00:00Z'
const BYBIT = 'BTCUSDT@bybit-perp'
/** One alone, and three within minutes of each other. */
const MOVES = [
  move(9, '2026-12-21T12:02:00Z'),
  move(8, '2026-12-20T06:30:00Z', { direction: 'up' }),
  move(7, '2026-12-20T06:10:00Z'),
  move(6, '2026-12-20T05:50:00Z'),
]

let cleanup = () => {}
beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  cleanup = () => {}
  useMoveFocus.getState().set(null)
  useGapNotice.getState().set(null)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

type Click = (param: never) => void

function mount({
  tf = '1h' as Timeframe,
  instrument = BYBIT,
  answer = [200, movesPage(MOVES)] as [number, unknown],
  bars = fixtureBars({ count: 200, tf, end: AS_OF }),
  older = false,
} = {}) {
  const asked: string[] = []
  vi.stubGlobal('fetch', async (input: URL | string) => {
    const url = new URL(String(input))
    asked.push(url.pathname + url.search)
    return new Response(JSON.stringify(answer[1]), {
      status: answer[0],
      headers: { 'content-type': 'application/json' },
    })
  })
  const chart = realChart(tf, bars)
  chart.controller.setHasOlder(older)
  // What `PriceChart` says once the candles are drawn.
  chart.store.setState({ ready: true, dataKey: `${instrument}|${tf}` })
  const clicks = new Set<Click>()
  vi.spyOn(chart.controller.chart, 'subscribeClick').mockImplementation(
    (h) => void clicks.add(h as never),
  )
  vi.spyOn(chart.controller.chart, 'paneSize').mockReturnValue({ width: 800, height: 600 })
  const set = vi.spyOn(MovesPrimitive.prototype, 'setMarks')
  const attach = vi.spyOn(chart.controller.candles, 'attachPrimitive')
  const frame = document.createElement('div')
  frame.tabIndex = 0
  document.body.append(frame)
  // Where `PriceChart` has it before the overlays mount; their listeners go on it.
  frame.append(chart.controller.chart.chartElement())
  const view = render(
    <Providers>
      <ChartContext value={chart.context}>
        <MovesLayer instrument={instrument} />
      </ChartContext>
    </Providers>,
    { container: frame.appendChild(document.createElement('div')) },
  )
  cleanup = () => {
    view.unmount()
    chart.destroy()
    frame.remove()
  }
  const primitive = () =>
    attach.mock.calls.map((c) => c[0]).find((p) => p instanceof MovesPrimitive)!
  const marked = () => waitFor(() => expect(set.mock.lastCall?.[0]).toHaveLength(MOVES.length))
  const click = (hovered: string) => {
    const element = chart.controller.chart.chartElement()
    const press = new MouseEvent('pointerdown', { bubbles: true })
    Object.defineProperty(press, 'pointerType', { value: 'mouse' })
    act(() => void element.dispatchEvent(press))
    act(() =>
      clicks.forEach((h) => h({ point: { x: 1, y: 1 }, hoveredObjectId: hovered } as never)),
    )
  }
  /** Whether the candle of a time is in the range the chart shows. */
  const inView = (iso: string) => {
    const index = chart.controller.timeToLogical(Date.parse(iso) / 1000 - 1)!
    const range = chart.controller.chart.timeScale().getVisibleLogicalRange()!
    return index >= range.from && index <= range.to
  }
  return { chart, set, asked, primitive, marked, click, inView, view }
}

const card = () => screen.queryByTestId('moves-card')
const summary = (chart: ReturnType<typeof mount>['chart']) =>
  chart.context.summaryLines.getSnapshot().get('moves')

describe('MovesLayer', () => {
  it('asks for the span shown, and groups the moves that are close', async () => {
    const { asked, primitive, marked, chart } = mount()
    await marked()
    expect(asked[0]).toMatch(/^\/price-moves\?limit=100&since=2026-12-\d\dT/)
    expect(asked[0]).not.toContain('until')
    const groups = primitive().inView()
    expect(groups.map(markText)).toEqual(['3 sudden moves', '↓ 1.8% in 5 min'])
    // On the candle that holds the move's last minute.
    const bar = chart.controller.loadedBars[groups[1]!.bar]!
    expect(bar.time).toBe(Date.parse('2026-12-21T12:00:00Z') / 1000)
    expect(summary(chart)).toMatch(
      /^Sudden moves: 4 in and around the time shown, the newest fell 1\.8% in 5 minutes at \d\d:02\.$/,
    )
  })

  it('marks a move on no candle but its own', async () => {
    const answer = [200, movesPage([move(1, '2026-10-01T00:00:00Z')])] as [number, unknown]
    const { set, primitive } = mount({ answer })
    await waitFor(() => expect(set.mock.lastCall?.[0]).toHaveLength(1))
    expect(primitive().inView()).toEqual([])
  })

  it('opens the card of a mark, with the parts of the News screen', async () => {
    const { marked, primitive, click } = mount()
    await marked()
    click(groupId(primitive().inView().at(-1)!))
    expect(card()).toHaveAccessibleName(/^Fell 1\.8% in 5 minutes, \d\d:02$/)
    expect(screen.getByText('BTCUSDT · Bybit perp')).toBeInTheDocument()
    expect(screen.getByText(/Context, not a signal\./)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show on chart' })).toBeNull()
    expect(screen.getByRole('link', { name: 'All sudden moves' })).toHaveAttribute(
      'href',
      '/news?tab=moves',
    )
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(card()).toBeNull()
  })

  it('lists the moves of a group, and opens one', async () => {
    const { marked, primitive, click } = mount()
    await marked()
    click(groupId(primitive().inView()[0]!))
    expect(card()).toHaveAccessibleName('3 sudden moves')
    const open = screen.getAllByRole('button', { name: /^Open: / })
    expect(open).toHaveLength(3)
    await userEvent.click(open[0]!)
    expect(card()).toHaveAccessibleName(/^Rose /)
    expect(card()).toHaveFocus()
    await userEvent.click(screen.getByRole('button', { name: 'All 3 moves' }))
    expect(card()).toHaveAccessibleName('3 sudden moves')
  })

  it('opens the moves in view from the keyboard', async () => {
    const { marked } = mount()
    await marked()
    await userEvent.click(screen.getByRole('button', { name: 'Sudden moves in view' }))
    expect(screen.getAllByRole('button', { name: /^Open: / })).toHaveLength(4)
    // Newest first, over all marks.
    const times = [...card()!.querySelectorAll('li time')].map((t) => t.getAttribute('datetime'))
    expect(times).toEqual(MOVES.map((m) => m.ended_at))
  })

  it.each([
    ['on 1w', { tf: '1w' as Timeframe }],
    ['on a market that is not Bitcoin', { instrument: 'ETHUSDT@bybit-perp' }],
  ])('asks for nothing %s', async (_, over) => {
    const { asked, set } = mount(over)
    await act(async () => {})
    expect(set).not.toHaveBeenCalled()
    expect(asked).toEqual([])
  })

  it('says nothing at all when there is no move', async () => {
    const { asked, chart } = mount({ answer: [200, movesPage([])] })
    await waitFor(() => expect(asked).toHaveLength(1))
    await act(async () => {})
    expect(summary(chart)).toBeUndefined()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('tells a screen reader when the moves cannot be loaded', async () => {
    const { chart } = mount({ answer: [404, { detail: 'Not Found' }] })
    await waitFor(() =>
      expect(summary(chart)).toBe('Sudden moves could not be loaded: none is marked.'),
    )
  })

  it('goes to the move "Show on chart" asked for, and opens its card', async () => {
    useMoveFocus.getState().set(MOVES[2]!)
    mount({ tf: '15m' })
    await waitFor(() => expect(card()).not.toBeNull())
    expect(card()).toHaveAccessibleName(/^Fell /)
    expect(useMoveFocus.getState().move).toBeNull()
  })

  it('says when the move asked for is older than the chart can load', async () => {
    useMoveFocus.getState().set(move(1, '2024-01-01T00:00:00Z'))
    mount({ tf: '15m' })
    await waitFor(() =>
      expect(useGapNotice.getState().text).toBe(
        'This move is older than the candles this chart can load.',
      ),
    )
    expect(card()).toBeNull()
  })

  // 800 bars of 15m, and 300 more before them that arrive as an older page.
  const all = fixtureBars({ count: 1100, tf: '15m', end: AS_OF })
  const recent = all.slice(300)
  const early = move(1, new Date((all[100]!.time + 300) * 1000).toISOString())
  const page = (m: ReturnType<typeof mount>, bars: typeof all) =>
    act(() => m.chart.controller.setData(`${BYBIT}|15m`, bars, []))

  it('scrolls the move into view', async () => {
    const asked = move(2, new Date((recent[100]!.time + 300) * 1000).toISOString())
    useMoveFocus.getState().set(asked)
    const m = mount({ tf: '15m', bars: recent })
    await waitFor(() => expect(card()).not.toBeNull())
    expect(m.inView(asked.ended_at)).toBe(true)
    expect(card()).not.toHaveTextContent('no candle')
  })

  it('loads an older page for the move, then opens its card', async () => {
    useMoveFocus.getState().set(early)
    const m = mount({ tf: '15m', bars: recent, older: true })
    await waitFor(() =>
      expect(m.chart.controller.chart.timeScale().getVisibleLogicalRange()!.from).toBeLessThan(1),
    )
    expect(card()).toBeNull()
    expect(useMoveFocus.getState().move).toBe(early)
    page(m, all)
    await waitFor(() => expect(card()).not.toBeNull())
    expect(m.inView(early.ended_at)).toBe(true)
  })

  it('stops going there when the user turns the wheel', async () => {
    useMoveFocus.getState().set(early)
    const m = mount({ tf: '15m', bars: recent, older: true })
    await waitFor(() =>
      expect(m.chart.controller.chart.timeScale().getVisibleLogicalRange()!.from).toBeLessThan(1),
    )
    fireEvent.wheel(m.chart.controller.chart.chartElement())
    expect(useMoveFocus.getState().move).toBeNull()
    page(m, all)
    await act(() => new Promise((resolve) => setTimeout(resolve, 60)))
    expect(card()).toBeNull()
  })

  it('goes back to where the user was when no older page holds the move', async () => {
    const m = mount({ tf: '15m', bars: recent, older: true })
    const time = m.chart.controller.chart.timeScale()
    // Once the chart has set its first view.
    await m.marked()
    await act(() => new Promise((resolve) => setTimeout(resolve, 60)))
    const before = time.getVisibleRange()
    act(() => useMoveFocus.getState().set(early))
    await waitFor(() => expect(time.getVisibleLogicalRange()!.from).toBeLessThan(1))
    // The last page, which does not reach the move.
    m.chart.controller.setHasOlder(false)
    page(m, all.slice(200))
    await waitFor(() => expect(useGapNotice.getState().text).not.toBeNull())
    await waitFor(() => expect(time.getVisibleRange()).toEqual(before))
  })

  it('says when the chart has no candle for the move, and keeps its card', async () => {
    const holed = recent.filter((_, i) => i < 95 || i > 105)
    useMoveFocus.getState().set(move(2, new Date((recent[100]!.time + 300) * 1000).toISOString()))
    mount({ tf: '15m', bars: holed })
    await waitFor(() => expect(card()).not.toBeNull())
    expect(card()).toHaveTextContent(
      'The chart has no candle for the time of this move, so it is not marked.',
    )
  })

  it('names the day of an old move when the span cannot be loaded', async () => {
    const asked = move(2, new Date((recent[100]!.time + 300) * 1000).toISOString())
    useMoveFocus.getState().set(asked)
    mount({ tf: '15m', bars: recent, answer: [404, { detail: 'Not Found' }] })
    await waitFor(() => expect(card()).not.toBeNull())
    expect(card()).toHaveAccessibleName(/, \d+ \w{3} \d\d:\d\d$/)
  })

  it('says so when no move is in view', async () => {
    const { marked, chart, primitive } = mount()
    await marked()
    act(() => chart.controller.chart.timeScale().setVisibleLogicalRange({ from: 0, to: 20 }))
    await waitFor(() => expect(primitive().inView()).toEqual([]))
    await userEvent.click(screen.getByRole('button', { name: 'Sudden moves in view' }))
    expect(card()).toHaveAccessibleName('Sudden moves')
    expect(card()).toHaveTextContent('No sudden move in view. Scroll the chart to find one.')
  })

  it('closes its card when the focus goes to something else in the chart', async () => {
    const { marked, primitive, click, view } = mount()
    await marked()
    click(groupId(primitive().inView()[0]!))
    expect(card()).not.toBeNull()
    const other = document.createElement('button')
    view.container.append(other)
    act(() => other.focus())
    expect(card()).toBeNull()
  })
})

describe('the marks', () => {
  const where = {
    x: () => 400,
    candle: () => ({ high: 100, low: 200 }),
    size: () => ({ width: 800, height: 600 }),
  }
  const spotOf = (m: PriceMove) =>
    moveSpots([{ bar: 1, marks: [{ at: m.ended_at, move: m }] }], where)[0]!

  it('stand past the end the move went to, each with a line to its candle', () => {
    for (const [m, past, end] of [
      [MOVES[0]!, (y: number) => y > 200, 200],
      [MOVES[1]!, (y: number) => y + 18 < 100, 100],
    ] as const) {
      const spot = spotOf(m)
      const [never, first] = spot.places(100, 18)
      // The first place is never taken, so that every other one gets the line.
      expect(never!.x).toBeNaN()
      expect(past(first!.y)).toBe(true)
      // To the end the label stands past.
      expect(spot.leader!({ ...first!, w: 100, h: 18 })).toEqual({ x: 400, y: end })
      // Never a must, nor a mark that may lie on candles.
      expect([spot.must, spot.shortOver, spot.look]).toEqual([undefined, undefined, 'outline'])
    }
  })

  it('takes no place whose line runs through more than one other candle', () => {
    // Candles 10 px apart; those to the right of the mark's reach far up and down.
    const wall = {
      x: (bar: number) => 400 + (bar - 1) * 10,
      candle: (bar: number) => (bar > 1 ? { high: 0, low: 600 } : { high: 100, low: 200 }),
      size: () => ({ width: 800, height: 600 }),
    }
    const mark = [{ bar: 1, marks: [{ at: AS_OF, move: MOVES[0]! }] }]
    const open = moveSpots(mark, where)[0]!.places(100, 18)
    const places = moveSpots(mark, wall)[0]!.places(100, 18)
    expect(places.length).toBeLessThan(open.length)
    // Straight above and below stay; nothing far to the right.
    expect(places).toContainEqual(open[1])
    expect(places.slice(1).every((p) => p.x <= 420)).toBe(true)
  })

  it('has no place off the pane', () => {
    const gone = moveSpots([{ bar: 1, marks: [{ at: AS_OF, move: MOVES[0]! }] }], {
      ...where,
      x: () => -5,
    })[0]!
    expect(gone.places(100, 18)).toEqual([])
  })

  it('asks for a span in wide steps, open at the newest candle', () => {
    const bars = fixtureBars({ count: 1000, tf: '15m', end: AS_OF })
    const past = spanOf(bars, { from: 100, to: 200 }, '15m')!
    expect(spanOf(bars, { from: 101, to: 201 }, '15m')).toEqual(past)
    expect(Date.parse(past.since) / 1000).toBeLessThanOrEqual(bars[100]!.time)
    expect(Date.parse(past.until!) / 1000).toBeGreaterThan(bars[200]!.time)
    expect(spanOf(bars, { from: 900, to: 1010 }, '15m')!.until).toBeUndefined()
    expect(spanOf([], { from: 0, to: 10 }, '15m')).toBeNull()
  })
})
