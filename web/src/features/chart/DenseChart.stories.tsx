import type { QueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import type { RouteObject } from 'react-router'

import { useLayout } from '@/app/layout'
import { ShellLayout } from '@/app/shell/ShellLayout'
import type { Bar } from '@/features/chart/candles'
import { gapKeys } from '@/features/gaps/api'
import { summaryKeys } from '@/features/mtf/summary'
import { pivotKeys } from '@/features/pivots/api'
import type { Scenario, Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { connected, connection, position, seedAccount } from '@/test/accountFixtures'
import { fixtureBars } from '@/test/candles'
import { events, instruments, resetStores } from '@/test/fixtures'
import { chartGapFixtures, fixturePivots, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { markedMarketContext } from '@/test/marketContextFixtures'
import { mtfSummary, seedCandles } from '@/test/mtfFixtures'
import { chartMoves, seedChartMoves } from '@/test/moveFixtures'
import { mark, newsMarks, seedNews, seedNewsMarks, seedPanelNews } from '@/test/newsFixtures'
import { allPlans, planFromBars, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { denseReleases } from '@/test/releaseFixtures'
import { roadMaps, seedRoadMaps } from '@/test/roadMapFixtures'
import {
  fixtureCorrection,
  fixtureDetail,
  fixtureScenarios,
  seedScenarioQueries,
} from '@/test/scenarioFixtures'
import { seedTrend, seedTrendHistory } from '@/test/trendFixtures'
import { useLive } from '@/stores/live'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

/*
 * The chart screen with every layer on at once, for the text check (`visual/text.spec.ts`): the
 * real shell and chart screen, made-up data. Not screenshot-tested.
 */

const KEY = instruments[0]!.key

interface Variant {
  tf?: Timeframe
  select?: 'plan' | 'inspector'
  indicators?: boolean
  /** A long and a short position at once. */
  hedge?: boolean
  /** Mirrored bars: a count pointing down, finished, with its correction running. */
  corrections?: boolean
  /** The main count's levels from years ago, far below the price. */
  far?: boolean
  /** The five shown counts end at the same point. */
  ends?: boolean
  longNames?: boolean
  /** Every price scaled so that the last close is this one. */
  lastPrice?: number
  tickSize?: number
  /** No unread alerts in the header. */
  quiet?: boolean
}

const screens: RouteObject[] = [
  {
    path: 'chart',
    lazy: async () => ({ Component: (await import('@/features/chart/ChartScreen')).ChartScreen }),
  },
]

function barsFor({ tf = '1d', corrections }: Variant): Bar[] {
  const bars = fixtureBars({ count: 600, tf, volatility: tf === '1d' ? 0.012 : 0.004 })
  if (!corrections) return bars
  const mirror = 2 * bars.at(-1)!.close
  return bars.map((b) => ({
    ...b,
    open: mirror - b.open,
    close: mirror - b.close,
    high: mirror - b.low,
    low: mirror - b.high,
  }))
}

const PRICE_KEYS = new Set(
  (
    'open high low close o h l c price zone zone_low zone_high fill_target entry_price mark_price ' +
    'liq_price liquidation_price stop take_profit done_level extreme basis invalidation ' +
    'cancel_above cancel_below perp spot'
  ).split(' '),
)

/** A copy of seeded data with every price multiplied by `factor`. */
function scaled(value: unknown, factor: number, isPrice = false): unknown {
  if (typeof value === 'number') return isPrice ? value * factor : value
  if (Array.isArray(value)) return value.map((v) => scaled(v, factor, isPrice))
  if (value === null || typeof value !== 'object') return value
  return Object.fromEntries(
    Object.entries(value).map(([k, v]) => [k, scaled(v, factor, PRICE_KEYS.has(k))]),
  )
}

function countsFor(variant: Variant, bars: Bar[]): Scenario[] {
  const tf = variant.tf ?? '1d'
  let counts = fixtureScenarios({ bars, tf })
  if (variant.corrections) {
    counts = [fixtureCorrection(counts[0]!).scenario, ...counts.slice(1)]
  }
  if (variant.ends) {
    const end = counts[0]!.waves.at(-1)!.end
    counts = counts.map((s, i) =>
      i < 5 ? { ...s, waves: [...s.waves.slice(0, -1), { ...s.waves.at(-1)!, end }] } : s,
    )
  }
  if (variant.far) {
    const close = bars.at(-1)!.close
    const main = counts[0]!
    counts = [
      {
        ...main,
        invalidation: { ...main.invalidation, price: close * 0.00005 },
        targets: [{ ...main.targets[0]!, zone: [close * 0.00008, close * 0.0001] }],
      },
      ...counts.slice(1),
    ]
  }
  return counts
}

function seed(variant: Variant) {
  return (c: QueryClient) => {
    const tf = variant.tf ?? '1d'
    const bars = barsFor(variant)
    const close = bars.at(-1)!.close
    seedCandles(c, KEY, tf, bars)
    if (tf !== '1d') seedCandles(c, KEY, '1d', fixtureBars({ count: 600, tf: '1d' }))
    const scenarios = countsFor(variant, bars)
    seedScenarioQueries(c, {
      instrument: KEY,
      tf,
      scenarios,
      details: scenarios.slice(0, 5).map((s) => fixtureDetail(s)),
    })
    seedGapQueries(c)
    const { cme, fvgs } = chartGapFixtures({ bars, tf, count: 12, fvgCount: 14 })
    c.setQueryData(
      gapKeys.list({
        instrument: ['BTC@cme-continuous'],
        kind: ['cme_session', 'maintenance'],
        tier: ['primary'],
        hidden: 'visible',
        limit: 2000,
      }),
      gapPage(cme),
    )
    c.setQueryData(
      gapKeys.list({
        instrument: [KEY],
        kind: ['fvg'],
        tf: [tf],
        status: ['open', 'partial'],
        limit: 2000,
      }),
      gapPage(fvgs),
    )
    const pivots = fixturePivots(bars, tf)
    for (const s of ['coarse', 'medium', 'fine'] as const)
      c.setQueryData(pivotKeys.level(KEY, tf, s), {
        ...pivots,
        levels: pivots.levels.filter((l) => l.sensitivity === s),
      })
    const plan = planFromBars(bars, tf, { analysis_instrument: KEY, id: 101 })
    seedPlanQueries(c, { plans: [plan, ...allPlans().slice(1)] })
    const long = position({
      instrument: KEY,
      entry_price: close * 0.996,
      liq_price: close * 0.93,
      exits: [
        { kind: 'stop', price: close * 0.98, qty: null, source: 'position' },
        { kind: 'take_profit', price: close * 1.03, qty: 0.05, source: 'order' },
        { kind: 'take_profit', price: close * 1.032, qty: 0.05, source: 'order' },
      ],
    })
    const short = position({
      instrument: KEY,
      side: 'short',
      position_idx: 2,
      entry_price: close * 1.008,
      liq_price: close * 1.07,
      exits: [
        { kind: 'stop', price: close * 1.022, qty: null, source: 'position' },
        { kind: 'take_profit', price: close * 0.965, qty: 0.12, source: 'order' },
      ],
    })
    seedAccount(c, {
      account: connected(connection()),
      positions: variant.hedge ? [{ ...long, position_idx: 1 }, short] : [long],
    })
    c.setQueryData(queryKeys.releases, denseReleases)
    c.setQueryData(queryKeys.marketContext, markedMarketContext)
    const round = (f: number) => Math.round((close * f) / 50) * 50
    const map = {
      ...roadMaps.waiting,
      ...(variant.longNames && {
        name: 'The long road from the spring high to the low that I expect next year',
      }),
      stages: roadMaps.waiting.stages.map((s, i) => ({
        ...s,
        low: round([0.88, 1.08, 0.8, 1.3][i]!),
        high: i === 3 ? null : round([0.91, 1.13, 0.84][i]!),
        cancel_above: i === 0 ? round(1.05) : s.cancel_above && round(1.3),
        window_from: ['2027-01-01', '2027-02-10', '2027-04-01', null][i] as string | null,
        window_to: ['2027-01-31', '2027-03-15', '2027-05-01', null][i] as string | null,
      })),
      active: {
        ...roadMaps.waiting.active!,
        entry_price: round(0.91),
        cancel_above: { price: round(1.05), own: true },
      },
      price: { price: close, at: '2026-12-21T14:59:00Z' },
    }
    seedRoadMaps(c, [map as typeof roadMaps.waiting])
    seedTrend(c)
    seedTrendHistory(c)
    seedNews(c)
    seedPanelNews(c)
    seedChartMoves(c, chartMoves)
    const end = bars.at(-1)!.time
    const marks = newsMarks({
      marks: Array.from({ length: 40 }, (_, i) =>
        mark(100 - i, new Date((end - i * 5.5 * 3600) * 1000).toISOString()),
      ),
      since: new Date((end - 40 * 6 * 3600) * 1000).toISOString(),
    })
    for (const n of ['15m', '1h', '4h', '1d'] as const) seedNewsMarks(c, n, marks)
    const summary = { asOf: null, summary: mtfSummary({ instrument: KEY, conflicts: 3 }) }
    for (const focus of [null, `scn-${tf}-1`, `scn-${tf}-2`])
      for (const f of [tf, null]) c.setQueryData(summaryKeys.live(KEY, focus, f), summary)
    if (variant.lastPrice !== undefined) {
      const factor = variant.lastPrice / close
      for (const query of c.getQueryCache().getAll()) {
        if (query.queryKey === queryKeys.instruments || query.state.data === undefined) continue
        c.setQueryData(query.queryKey, scaled(query.state.data, factor))
      }
    }
  }
}

function Shell() {
  const layout = useLayout()
  useEffect(() => useUi.getState().setLayoutMode(layout.mode), [layout.mode])
  return <ShellLayout layout={layout} />
}

const meta = preview.meta({
  title: 'Chart/Dense',
  component: ShellLayout,
  parameters: { layout: 'fullscreen' },
  excludeStories: ['denseStory'],
})

/** One story: everything on, plus what `variant` adds. */
export function denseStory(variant: Variant = {}) {
  const tf = variant.tf ?? '1d'
  const list: Instrument[] | undefined =
    variant.tickSize === undefined
      ? undefined
      : instruments.map((i) => (i.key === KEY ? { ...i, tick_size: variant.tickSize! } : i))
  return {
    beforeEach: () => {
      resetStores()
      useUi.setState({
        instrument: KEY,
        timeframe: tf,
        pivotSensitivity: 'medium' as const,
        panes: { volume: true, rsi: !!variant.indicators, macd: !!variant.indicators },
        showRoadMap: true,
      })
      if (variant.select)
        useUi.setState({
          selection: { kind: 'plan', id: '101' },
          inspectorOpen: variant.select === 'inspector',
        })
      useLive.getState().setConnection('live')
      for (const row of events.slice(0, variant.quiet ? 0 : 3)) useLive.getState().receive(row)
    },
    render: () => (
      <Providers screens={screens} instruments={list} seed={seed(variant)}>
        <Shell />
      </Providers>
    ),
  }
}

export const Everything = meta.story(denseStory())
export const PlanSelected = meta.story(denseStory({ select: 'plan' }))
export const PlanDetails = meta.story(denseStory({ select: 'inspector' }))
export const Hedge = meta.story(denseStory({ select: 'plan', hedge: true }))
export const Corrections = meta.story(denseStory({ corrections: true }))
export const FarLevels = meta.story(denseStory({ far: true }))
export const SameEnds = meta.story(denseStory({ ends: true }))
export const LongNames = meta.story(denseStory({ select: 'plan', longNames: true }))
export const TinyPrices = meta.story(
  denseStory({ select: 'plan', lastPrice: 0.00001234, tickSize: 0.00000001 }),
)
export const HugePrices = meta.story(
  denseStory({ select: 'plan', lastPrice: 1_234_567.89, tickSize: 0.01 }),
)
export const Indicators = meta.story(denseStory({ select: 'plan', indicators: true }))
