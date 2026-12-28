import { render } from '@testing-library/react'
import type { IChartApi, MouseEventParams } from 'lightweight-charts'
import { afterEach, describe, expect, it, vi, type Mock } from 'vitest'

import { createChartStore } from '@/features/chart/chartStore'
import {
  CLICK_ORDER,
  nearest,
  rectDistance,
  TOUCH_HIT,
  useClickTarget,
  type TouchHit,
} from '@/features/chart/clickTarget'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'

type Kind = 'line' | 'label' | 'pill' | 'band'
const LOOK = {
  line: { zOrder: 'normal', hitTestPriority: 1 },
  label: { zOrder: 'top', hitTestPriority: 1 },
  pill: { zOrder: 'top', hitTestPriority: 2 },
  band: { zOrder: 'bottom', hitTestPriority: 0 },
} as const
const hit = (externalId: string, kind: Kind, distance = 0): TouchHit => ({
  externalId,
  distance,
  cursorStyle: 'pointer',
  ...LOOK[kind],
})

describe('which hit a finger means', () => {
  it('is a line before a label or point beside the finger, and that before a band', () => {
    expect(
      nearest([hit('band', 'band'), hit('label', 'label', 3), hit('line', 'line', 15)])?.externalId,
    ).toBe('line')
    expect(nearest([hit('band', 'band'), hit('pill', 'pill', 15)])?.externalId).toBe('pill')
    expect(nearest([hit('band', 'band'), hit('label', 'label', 15)])?.externalId).toBe('label')
  })

  it.each(['label', 'pill'] as const)(
    'is the %s right under the finger before any line',
    (kind) => {
      expect(nearest([hit('line', 'line'), hit('under', kind)])?.externalId).toBe('under')
    },
  )

  it('is the nearest of a kind, and the first of equals', () => {
    expect(nearest([hit('a', 'line', 9), hit('b', 'line', 2)])?.externalId).toBe('b')
    expect(nearest([hit('a', 'label', 3), null, hit('b', 'pill', 3)])?.externalId).toBe('a')
    expect(nearest([null])).toBeNull()
  })

  it('measures from a point to a line or a band', () => {
    expect(rectDistance(5, 13, 0, 10, 10, 10)).toBe(3)
    expect(rectDistance(13, 14, 0, 10, 10, 10)).toBe(5)
    expect(rectDistance(5, 5, 10, 10, 0, 0)).toBe(0)
  })
})

/** A chart as far as clicks need one: its element and its click subscribers. */
function fakeChart() {
  const element = document.createElement('div')
  const clicks = new Set<(p: MouseEventParams) => void>()
  const moves = new Set<(p: MouseEventParams) => void>()
  const chart = {
    subscribeCrosshairMove: (f: (p: MouseEventParams) => void) => moves.add(f),
    unsubscribeCrosshairMove: (f: (p: MouseEventParams) => void) => moves.delete(f),
    chartElement: () => element,
    subscribeClick: (f: (p: MouseEventParams) => void) => clicks.add(f),
    unsubscribeClick: (f: (p: MouseEventParams) => void) => clicks.delete(f),
  } as unknown as IChartApi
  const press = (pointerType: string, isPrimary = true) =>
    element.dispatchEvent(Object.assign(new Event('pointerdown'), { pointerType, isPrimary }))
  const click = (params: Record<string, unknown> = {}) => {
    for (const f of clicks)
      f({ point: { x: 1, y: 2 }, paneIndex: 0, ...params } as MouseEventParams)
  }
  const move = (point?: { x: number; y: number }) => {
    for (const f of moves) f({ point } as MouseEventParams)
  }
  return { chart, clicks, moves, press, click, move }
}

function setup(hits: Record<string, TouchHit | null>) {
  const fake = fakeChart()
  const store = createChartStore()
  const value = { chart: fake.chart, store } as unknown as ChartContextValue
  type Props = Parameters<typeof useClickTarget>[0]
  const got: Record<string, Mock<Props['onClick']>> = {}
  const asked: Record<string, Mock<Props['touchHit']>> = {}
  const Target = ({ name, order }: { name: string; order: number }) => {
    useClickTarget({ order, touchHit: asked[name]!, onClick: got[name]! })
    return null
  }
  for (const name of Object.keys(CLICK_ORDER)) {
    got[name] = vi.fn()
    asked[name] = vi.fn(() => hits[name] ?? null)
  }
  const view = render(
    <ChartContext.Provider value={value}>
      {/* Mounted back to front: the order is theirs, not the mounting's. */}
      {Object.entries(CLICK_ORDER)
        .reverse()
        .map(([name, order]) => (
          <Target key={name} name={name} order={order} />
        ))}
    </ChartContext.Provider>,
  )
  const ids = () =>
    Object.fromEntries(Object.entries(got).map(([n, f]) => [n, f.mock.lastCall?.[0]]))
  return { ...fake, store, view, ids, got, asked }
}

afterEach(() => vi.restoreAllMocks())

const nothing = {
  positions: null,
  plans: null,
  scenarios: null,
  gaps: null,
  fvgs: null,
  roadmap: null,
  news: null,
  moves: null,
  marks: null,
}

describe('a tap', () => {
  it.each(['touch', 'pen'])('(%s) asks each overlay and ignores the hover', (pointerType) => {
    const t = setup({ gaps: hit('gap:1', 'band') })
    t.store.setState({ hovered: { id: 'plan:1:stop', x: 0, y: 0 } })
    t.press(pointerType)
    t.click({ hoveredInfo: { objectId: 'plan:1:stop' }, hoveredObjectId: 'plan:1:stop' })
    expect(t.asked.gaps).toHaveBeenCalledWith(1, 2, TOUCH_HIT)
    expect(t.ids()).toEqual({ ...nothing, gaps: 'gap:1' })
  })

  it('reaches one overlay only: the line, and of two equally near the first in order', () => {
    const t = setup({
      plans: hit('plan:1:stop', 'line', 4),
      positions: hit('pos:a', 'line', 4),
      scenarios: hit('scn|a|w1', 'pill', 3),
      gaps: hit('gap:1', 'band'),
    })
    t.press('touch')
    t.click()
    expect(t.ids()).toEqual({ ...nothing, positions: 'pos:a' })
  })

  it('takes a gap label under the finger over the position line through it', () => {
    const t = setup({ positions: hit('pos:a', 'line'), gaps: hit('gap:1', 'label') })
    t.press('touch')
    t.click()
    expect(t.ids()).toEqual({ ...nothing, gaps: 'gap:1' })
  })

  it('on empty space, or off the price pane, leaves nothing to anyone', () => {
    const t = setup({ plans: hit('plan:1:stop', 'line') })
    t.press('touch')
    t.click({ paneIndex: 1 })
    expect(t.ids()).toEqual(nothing)
    expect(t.asked.plans).not.toHaveBeenCalled()
    expect(t.got.positions).toHaveBeenCalledTimes(1)
  })
})

describe('a pinch', () => {
  it('is no tap, and the tap after it is one', () => {
    const t = setup({ plans: hit('plan:1:stop', 'line') })
    t.press('touch')
    t.press('touch', false)
    t.click()
    expect(t.got.plans).not.toHaveBeenCalled()
    t.press('touch')
    t.click()
    expect(t.ids().plans).toBe('plan:1:stop')
  })
})

describe('a tap with the crosshair up', () => {
  it('that removes it opens nothing, and the next one reaches the shape', () => {
    const t = setup({ plans: hit('plan:1:stop', 'line') })
    t.press('touch')
    t.move()
    t.click()
    expect(t.got.plans).not.toHaveBeenCalled()
    t.press('touch')
    t.click()
    expect(t.ids().plans).toBe('plan:1:stop')
  })

  it('that leaves it up reaches the shape', () => {
    const t = setup({ plans: hit('plan:1:stop', 'line') })
    // Removed before the press, and moved during it: neither is this press's removal.
    t.move()
    t.press('touch')
    t.move({ x: 1, y: 2 })
    t.click()
    expect(t.ids().plans).toBe('plan:1:stop')
  })
})

describe('a mouse click', () => {
  it('goes by the hover alone', () => {
    const t = setup({ plans: hit('plan:1:stop', 'line') })
    t.press('mouse')
    t.click({ hoveredInfo: { objectId: 'gap:7' } })
    expect(Object.values(t.ids())).toEqual(Array(Object.keys(CLICK_ORDER).length).fill('gap:7'))
    t.click({ hoveredObjectId: 'fvg:2' })
    expect(t.ids().fvgs).toBe('fvg:2')
    t.click()
    expect(t.ids()).toEqual(nothing)
    t.store.setState({ hovered: { id: 'gap:8', x: 0, y: 0 } })
    t.click()
    expect(t.ids().gaps).toBe('gap:8')
    for (const ask of Object.values(t.asked)) expect(ask).not.toHaveBeenCalled()
  })
})

it('listens once per chart, and stops with the last overlay', () => {
  const t = setup({})
  expect(t.clicks.size).toBe(1)
  t.view.unmount()
  expect(t.clicks.size).toBe(0)
  expect(t.moves.size).toBe(0)
})
