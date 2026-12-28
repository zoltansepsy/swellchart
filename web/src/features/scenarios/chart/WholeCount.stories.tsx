import { useEffect, useState } from 'react'

import { PositionChip } from '@/features/account/chart/PositionChip'
import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { PhoneSlots } from '@/features/chart/bar/rows'
import { PlanOverlay } from '@/features/plans/chart/PlanOverlay'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { WholeCountLayer } from '@/features/scenarios/chart/WholeCountLayer'
import type { Scenario, Timeframe } from '@/lib/contract'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { planFromBars } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const PERP = instruments[1]!

/**
 * Invented prices that run through the turns of a count, each given as bars back from the newest
 * and a price, and the count over them.
 */
function history(tf: Timeframe, length: number, turns: [number, number][], labels: string[]) {
  const noise = fixtureBars({ count: length, tf, start: turns[0]![1] })
  const round = (n: number) => Math.round(n * 100) / 100
  const last = noise.length - 1
  const path = (i: number) => {
    const back = last - i
    const b = turns.findIndex(([at]) => at <= back)
    if (b === 0) return turns[0]![1]
    const [fromAt, from] = turns[b - 1]!
    const [toAt, to] = turns[b]!
    return from * (to / from) ** ((fromAt - back) / (fromAt - toAt))
  }
  const bars = noise.map((bar, i) => {
    const wiggle = 1 + Math.sin(i / 9) * 0.012 + Math.sin(i / 61) * 0.02
    const open = round(path(i) * wiggle)
    const close = round(path(Math.min(last, i + 1)) * wiggle)
    const high = round(Math.max(open, close) * 1.008)
    const low = round(Math.min(open, close) * 0.992)
    return { ...bar, open, close, high, low }
  })
  const point = ([back, price]: [number, number]) => ({
    ts: new Date((bars[last - back]!.time as number) * 1000).toISOString(),
    price,
    provisional: back === 0,
  })
  const newest = turns.at(-1)![1]
  const up = newest > turns.at(-2)![1]
  const count: Scenario = {
    ...fixtureScenarios({ bars: fixtureBars({ count: 300, tf }), tf })[0]!,
    instrument: PERP.key,
    degree: 'Primary',
    direction: turns[1]![1] > turns[0]![1] ? 'up' : 'down',
    pattern: labels.length === 3 ? 'zigzag' : 'impulse',
    position: `wave ${labels.at(-1)} in progress`,
    waves: labels.map((label, i) => ({
      label,
      start: point(turns[i]!),
      end: point(turns[i + 1]!),
      confirmed: i < labels.length - 1,
    })),
    invalidation: {
      price: round(turns.at(-2)![1]),
      rule: 'the last wave past its start',
      trigger: 'close_beyond',
    },
    targets: [1.2, 1.45].map((f, i) => {
      const level = newest * (up ? f : 1 / f)
      return {
        zone: [round(level * 0.98), round(level * 1.02)] as [number, number],
        basis: ['5 = 0.618 × 1'],
        strength: i === 0 ? 0.8 : 0.6,
        confluence: [],
      }
    }),
  }
  return { bars, count }
}

/** A position around the newest close. */
function held(close: number) {
  const at = (f: number) => Math.round(close * f * 10) / 10
  return position({
    entry_price: at(1.04),
    mark_price: close,
    liq_price: at(0.8),
    stop: at(0.92),
    take_profit: null,
    exits: [{ kind: 'stop', price: at(0.92), qty: null, source: 'position' }],
  })
}

/** The chart with a count asked for as a whole; `mine`: with a position and a plan on it. */
function WholeCount({
  tf,
  data: { bars, count },
  mine = false,
}: {
  tf: Timeframe
  data: ReturnType<typeof history>
  mine?: boolean
}) {
  const [phone] = useState(() => window.innerWidth < 640)
  useState(() => useUi.setState({ layoutMode: phone ? 'phone' : 'desktop' }))
  const log = useWholeCount((s) => s.logScale)
  useEffect(() => useWholeCount.getState().show(count), [count])
  const picked: ChartScenarios = {
    status: 'success',
    error: null,
    retry: () => {},
    extra: null,
    select: () => {},
    all: [count],
    top: [count],
    shown: [count],
    highlighted: count,
  }
  const chart = (slots?: PhoneSlots) => (
    <ChartStory
      instrument={PERP}
      timeframe={tf}
      candles={candlesState(bars, { hasOlder: false, key: `${PERP.key}|${tf}` })}
      log={log}
      forming={false}
      bare={phone}
      fill={phone}
      legendExtra={[
        { owner: 'scenarios', node: <ScenarioPicker state={picked} decimals={2} /> },
        { owner: 'positions', node: mine ? <PositionChip instrument={PERP} /> : null },
      ]}
      overlays={
        <>
          {slots && (
            <PhoneRows
              slots={slots}
              instrument={PERP}
              scenarios={picked}
              stream="live"
              loading={false}
            />
          )}
          <ScenarioLayer shown={[count]} highlighted={count} total={1} hidePassed={phone} />
          <WholeCountLayer
            counts={picked}
            olderFailed={false}
            hasOlder={false}
            loadingOlder={false}
            row={phone ? (slots?.view ?? null) : undefined}
          />
          {mine && <PositionLayer instrument={PERP} />}
          {mine && <PlanOverlay plan={planFromBars(bars, tf)} series="perp" revealKey={null} />}
        </>
      }
    />
  )
  if (!phone) return chart()
  return (
    <div className="h-dvh">
      <PhoneLayout instrument={PERP.key} chart={chart} />
    </div>
  )
}

const start = (tf: Timeframe) => () => {
  resetStores()
  useWholeCount.getState().clear()
  useUi.setState({ instrument: PERP.key, timeframe: tf })
}

const five = history(
  '1d',
  5000,
  [
    [4999, 200],
    [4200, 3000],
    [3500, 900],
    [2000, 30_000],
    [1100, 9000],
    [0, 98_000],
  ],
  ['1', '2', '3', '4', '5'],
)

const zigzag = history(
  '4h',
  1200,
  [
    [900, 110_000],
    [480, 78_000],
    [220, 97_000],
    [0, 86_000],
  ],
  ['A', 'B', 'C'],
)

const meta = preview.meta({
  title: 'Chart/Whole count',
  component: WholeCountLayer,
  parameters: { layout: 'fullscreen' },
  args: { counts: null, olderFailed: false, hasOlder: false, loadingOlder: false },
})

/** Five waves over 5,000 daily bars, on a log scale. */
export const FiveWaves = meta.story({
  beforeEach: start('1d'),
  // The providers stay outside: their router keeps the element it was first given.
  render: () => (
    <Providers>
      <WholeCount tf="1d" data={five} />
    </Providers>
  ),
})

/** A zigzag on 4h, with one's own position and a plan. */
export const Zigzag = meta.story({
  beforeEach: start('4h'),
  render: () => (
    <Providers
      seed={(c) =>
        seedAccount(c, { account: connected(), positions: [held(zigzag.bars.at(-1)!.close)] })
      }
    >
      <WholeCount tf="4h" data={zigzag} mine />
    </Providers>
  ),
})
