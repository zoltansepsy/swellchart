import { countFigure } from '@/test/calibrationFixtures'
import type { QueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'
import type { Scenario } from '@/lib/contract'

import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import {
  useChartScenarios,
  type ChartScenarios,
} from '@/features/scenarios/chart/useChartScenarios'
import { ApiError } from '@/lib/api'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import {
  fixtureScenarios,
  fixtureTimeWindow,
  seedLastClose,
  seedScenarioQueries,
} from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const BTC = instruments[0]!
const daily = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars: daily, tf: '1d' })

function seed(client: QueryClient) {
  seedScenarioQueries(client, { instrument: BTC.key, tf: '1d', scenarios })
  seedLastClose(client, { instrument: BTC.key, tf: '1d', bars: daily })
}

declare global {
  interface Window {
    /** A page position on one count's line away from the others'; for the click test. */
    /** Where the price axis starts, in page pixels; for the phone layout test. */
    __axisLeft?: () => number
    __scenarioProbe?: (id: string) => { x: number; y: number } | null
  }
}

/**
 * Gives the interaction test a page position on one count's line that no other count's line is
 * near (the counts share pivots, so most of a ghost lies under the highlighted count).
 */
function Probe({ shown }: { shown: readonly Scenario[] }) {
  const { controller, chart, candles } = useChart()
  useEffect(() => {
    type P = { x: number; y: number }
    const toPoint = (ts: string | null | undefined, price: number | null | undefined): P | null => {
      if (!ts || price == null) return null
      const logical = controller.timeToLogical(Date.parse(ts) / 1000)
      const x = logical === null ? null : chart.timeScale().logicalToCoordinate(logical)
      const y = candles.priceToCoordinate(price)
      return x === null || y === null ? null : { x, y }
    }
    const legs = (s: Scenario) =>
      s.waves.flatMap((w) => {
        const a = toPoint(w.start.ts, w.start.price)
        const b = toPoint(w.end.ts, w.end.price)
        return a && b ? [[a, b] as const] : []
      })
    const distance = (p: P, [a, b]: readonly [P, P]) => {
      const dx = b.x - a.x
      const dy = b.y - a.y
      const len2 = dx * dx + dy * dy
      const t =
        len2 === 0 ? 0 : Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2))
      return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy))
    }
    window.__axisLeft = () =>
      chart.chartElement().getBoundingClientRect().left + chart.timeScale().width()
    window.__scenarioProbe = (id) => {
      const mine = shown.find((x) => x.scenario_id === id)
      if (!mine) return null
      const others = shown.filter((x) => x !== mine).flatMap(legs)
      let best: { p: P; gap: number } | null = null
      for (const leg of legs(mine)) {
        for (let i = 1; i < 10; i++) {
          const f = i / 10
          const p = {
            x: leg[0].x + (leg[1].x - leg[0].x) * f,
            y: leg[0].y + (leg[1].y - leg[0].y) * f,
          }
          // On the pane, clear of the legend at the top and the axes.
          const el = chart.chartElement()
          if (p.x < 20 || p.x > el.clientWidth - 100 || p.y < 160 || p.y > el.clientHeight - 80)
            continue
          const gap = Math.min(...others.map((o) => distance(p, o)))
          if (!best || gap > best.gap) best = { p, gap }
        }
      }
      if (!best) return null
      const box = chart.chartElement().getBoundingClientRect()
      return { x: box.left + best.p.x, y: box.top + best.p.y }
    }
    return () => {
      delete window.__scenarioProbe
      delete window.__axisLeft
    }
  }, [shown, controller, chart, candles])
  return null
}

/** The chart screen's wiring for the counts: the picker in the legend, the layer on the chart. */
function ChartWithScenarios() {
  const state = useChartScenarios(BTC.key, '1d', { enabled: true })
  useEffect(() => {
    ;(window as unknown as { __scenarioIds?: string[] }).__scenarioIds = state.shown.map(
      (s) => s.scenario_id,
    )
  }, [state.shown])
  return (
    <ChartStory
      candles={candlesState(daily)}
      legendExtra={[{ owner: 'scenarios', node: <ScenarioPicker state={state} decimals={2} /> }]}
      overlays={
        state.status === 'success' ? (
          <>
            <ScenarioLayer
              shown={state.shown}
              highlighted={state.highlighted}
              total={state.all.length}
            />
            <Probe shown={state.shown} />
          </>
        ) : null
      }
    />
  )
}

const base = (selectRank?: number) => () => {
  resetStores()
  useUi.setState({ instrument: BTC.key, timeframe: '1d' })
  if (selectRank !== undefined) {
    useUi.getState().select({ kind: 'scenario', id: scenarios[selectRank - 1]!.scenario_id })
  }
}

const meta = preview.meta({
  title: 'Chart/Scenarios',
  component: ScenarioLayer,
  parameters: { layout: 'fullscreen' },
  beforeEach: base(),
})

const render = () => (
  <Providers seed={seed}>
    <ChartWithScenarios />
  </Providers>
)

/** Rank 1 highlighted; the other four ghosted with their rank digit. */
export const Default = meta.story({ render })

/** After `]`: rank 2 is the focus. */
export const SecondHighlighted = meta.story({ beforeEach: base(2), render })

/** A count below the top five, picked on the Scenarios screen: a sixth chip. */
export const CandidateHighlighted = meta.story({ beforeEach: base(7), render })

function state(over: Partial<ChartScenarios>): ChartScenarios {
  return {
    status: 'success',
    error: null,
    retry: () => {},
    all: [],
    top: [],
    shown: [],
    highlighted: null,
    extra: null,
    select: () => {},
    ...over,
  }
}

/** The picker alone in its four non-default states. */
export const PickerStates = meta.story({
  render: () => (
    <Providers>
      <div className="flex w-[34rem] max-w-full flex-col gap-4 rounded-md bg-chart-background p-3">
        <ScenarioPicker state={state({ status: 'pending' })} decimals={2} />
        <ScenarioPicker
          state={state({ status: 'error', error: new TypeError('offline') })}
          decimals={2}
        />
        <ScenarioPicker
          state={state({ status: 'error', error: new ApiError(501, 'not built') })}
          decimals={2}
        />
        <ScenarioPicker state={state({})} decimals={2} />
      </div>
    </Providers>
  ),
})

export const Calibrated = meta.story({
  render: () => (
    <Providers
      seed={(client) => {
        seed(client)
        seedScenarioQueries(client, {
          instrument: BTC.key,
          tf: '1d',
          scenarios: scenarios.map((s) => ({ ...s, calibrated: countFigure() })),
        })
      }}
    >
      <ChartWithScenarios />
    </Providers>
  ),
})

/**
 * With time windows on: the target bands are stronger between the window's two dates. The bands
 * are widened here so the difference shows.
 */
export const TimeWindows = meta.story({
  render: () => {
    const window = {
      start: '2026-12-01T00:00:00Z',
      likely: '2026-12-12T00:00:00Z',
      end: '2027-01-20T00:00:00Z',
      basis: '1',
    }
    const widened = scenarios.map((s) =>
      fixtureTimeWindow(
        {
          ...s,
          targets: s.targets.map((t) => ({
            ...t,
            zone: [t.zone[0] * 0.99, t.zone[1] * 1.01] as [number, number],
          })),
        },
        window,
      ),
    )
    return (
      <Providers
        seed={(client) => {
          seed(client)
          seedScenarioQueries(client, { instrument: BTC.key, tf: '1d', scenarios: widened })
        }}
      >
        <ChartWithScenarios />
      </Providers>
    )
  },
})
