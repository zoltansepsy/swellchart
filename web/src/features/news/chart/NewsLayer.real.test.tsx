import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ABOVE_RELEASES } from '@/features/chart/overlays/bottomBand'
import { ChartContext } from '@/features/chart/overlays/context'
import { SPOT_HEIGHT } from '@/features/chart/overlays/labels/layout'
import { NewsLayer } from '@/features/news/chart/NewsLayer'
import { groupId, NewsPrimitive } from '@/features/news/chart/NewsPrimitive'
import type { Timeframe } from '@/lib/contract'
import type { MarksTimeframe, NewsMarks } from '@/lib/news'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { AS_OF, mark, newsMarks, seedNewsMarks } from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'
import type { Logical } from 'lightweight-charts'
import { realChart, stubCanvas } from '@/test/realChart'

let cleanup = () => {}
beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  cleanup = () => {}
  vi.restoreAllMocks()
})

type Click = (param: never) => void

function mount(tf: Timeframe = '1h', data: NewsMarks = newsMarks()) {
  const chart = realChart(tf, fixtureBars({ count: 200, tf, end: AS_OF }))
  const clicks = new Set<Click>()
  vi.spyOn(chart.controller.chart, 'subscribeClick').mockImplementation(
    (h) => void clicks.add(h as never),
  )
  vi.spyOn(chart.controller.chart, 'paneSize').mockReturnValue({ width: 800, height: 600 })
  const set = vi.spyOn(NewsPrimitive.prototype, 'setMarks')
  const attach = vi.spyOn(chart.controller.candles, 'attachPrimitive')
  // The layer's card is placed in the chart's frame, beside the chart itself.
  const frame = document.createElement('div')
  frame.tabIndex = 0
  document.body.append(frame)
  const view = render(
    <Providers seed={(c) => tf !== '1w' && seedNewsMarks(c, tf as MarksTimeframe, data)}>
      <ChartContext value={chart.context}>
        <NewsLayer />
      </ChartContext>
    </Providers>,
    { container: frame },
  )
  // After the first render, which empties its container.
  frame.append(chart.controller.chart.chartElement())
  cleanup = () => {
    view.unmount()
    chart.destroy()
    frame.remove()
  }
  const element = chart.controller.chart.chartElement()
  /** A press and the library's click, at a point, with what it says is hovered. */
  const click = (pointerType: string, point: { x: number; y: number }, hovered?: string) => {
    const press = new MouseEvent('pointerdown', { bubbles: true })
    Object.defineProperty(press, 'pointerType', { value: pointerType })
    act(() => void element.dispatchEvent(press))
    act(() => clicks.forEach((h) => h({ point, hoveredObjectId: hovered } as never)))
  }
  const primitive = () =>
    attach.mock.calls.map((c) => c[0]).find((p) => p instanceof NewsPrimitive)!
  /** The newest mark's middle. */
  const newest = () => {
    const group = primitive().inView().at(-1)!
    // The label layer is drawn by the library, so its hit is given here.
    const x = chart.controller.logicalToX(group.bar as Logical)!
    const y = 600 - ABOVE_RELEASES - SPOT_HEIGHT / 2
    vi.spyOn(chart.controller.labels, 'hitTest').mockImplementation((px, py) =>
      Math.hypot(px - x, py - y) < 16
        ? { externalId: groupId(group), zOrder: 'top', hitTestPriority: 1, distance: 0 }
        : null,
    )
    return { x, y }
  }
  return { chart, set, frame, click, primitive, newest }
}

const card = () => screen.queryByTestId('news-card')

describe('NewsLayer', () => {
  it('gives the marks to the chart and a line to a screen reader', () => {
    const { set, chart } = mount()
    expect(set.mock.lastCall?.[0]).toHaveLength(6)
    expect(chart.context.summaryLines.getSnapshot().get('news')).toMatch(/^News marks: 6 since /)
  })

  it('draws nothing on 1w', () => {
    expect(mount('1w').set).not.toHaveBeenCalled()
  })

  it('opens the headlines of a mark on a mouse click, and closes on a click elsewhere', () => {
    const { click, newest } = mount()
    click('mouse', newest(), 'news:8')
    expect(card()).toHaveTextContent('Example Chain fund draws fresh money')
    expect(card()).toHaveTextContent('Edit seen')
    expect(card()).toHaveTextContent('News marks start ')
    click('mouse', { x: 5, y: 5 }, 'gap:3')
    expect(card()).toBeNull()
  })

  it('opens them on a tap near a mark, whatever is still hovered', () => {
    const { click, newest } = mount()
    const { x, y } = newest()
    click('touch', { x: x + 4, y: y - 12 }, 'plan:1:stop')
    expect(card()).toHaveTextContent('Example Chain fund')
    click('touch', { x, y: y - 100 }, 'news:8')
    expect(card()).toBeNull()
  })

  it('lists the marks in view for the keyboard, and gives the focus back on Escape', () => {
    mount()
    const button = screen.getByRole('button', { name: 'News headlines in view' })
    button.focus()
    fireEvent.click(button)
    expect(card()).toHaveFocus()
    expect(card()).toHaveTextContent('Invented headline 3')
    fireEvent.keyDown(card()!, { key: 'Escape' })
    expect(card()).toBeNull()
    expect(button).toHaveFocus()
  })

  it('keeps Escape to itself while a card is open', () => {
    const { click, newest, frame } = mount()
    const heard = vi.fn()
    window.addEventListener('keydown', heard)
    click('mouse', newest(), 'news:8')
    fireEvent.keyDown(frame, { key: 'Escape' })
    expect(card()).toBeNull()
    expect(heard).not.toHaveBeenCalled()
    fireEvent.keyDown(frame, { key: 'Escape' })
    expect(heard).toHaveBeenCalled()
    window.removeEventListener('keydown', heard)
  })

  it.each<[string, (chart: HTMLElement, frame: HTMLElement) => unknown]>([
    ['an arrow key on the chart', (_, frame) => fireEvent.keyDown(frame, { key: 'ArrowLeft' })],
    ['the _ key on the chart', (_, frame) => fireEvent.keyDown(frame, { key: '_' })],
    ['a press outside the chart', () => fireEvent.pointerDown(document.body)],
    ['the wheel', (chart) => fireEvent.wheel(chart)],
    ['the close button', () => fireEvent.click(screen.getByRole('button', { name: 'Close' }))],
  ])('closes on %s', (_, leave) => {
    const { click, newest, frame, chart } = mount()
    click('mouse', newest(), 'news:8')
    expect(card()).not.toBeNull()
    act(() => void leave(chart.controller.chart.chartElement(), frame))
    expect(card()).toBeNull()
  })

  it('names at most eight and leads to the News screen for the rest', () => {
    const at = new Date(Date.parse(AS_OF) - 3_600_000).toISOString()
    const many = Array.from({ length: 12 }, (_, i) =>
      mark(12 - i, at, { title: `<b>Bold ${12 - i}</b>`, link: 'javascript:alert(1)' }),
    )
    const { click, newest } = mount('1h', newsMarks({ marks: many }))
    click('mouse', newest(), 'news:12')
    expect(screen.getAllByRole('listitem')).toHaveLength(8)
    expect(screen.getByRole('link', { name: 'and 4 more' })).toHaveAttribute('href', '/news')
    expect(card()).toHaveTextContent('<b>Bold 12</b>')
    expect(card()!.querySelectorAll('a')).toHaveLength(1)
  })

  it('says that 4h and 1d show official sources', () => {
    const { click, newest } = mount('4h', newsMarks({ official_only: true }))
    const id = `news:${newsMarks().marks[0]!.id}`
    click('mouse', newest(), id)
    expect(card()).toHaveTextContent('News from official sources')
  })
})
