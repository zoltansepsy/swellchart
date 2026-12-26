import type { UTCTimestamp } from 'lightweight-charts'
import { useEffect, useMemo, useState } from 'react'

import { PriceChart } from '@/features/chart/PriceChart'
import type { Bar } from '@/features/chart/candles'
import { useChart, useLevels, useSpots } from '@/features/chart/overlays/hooks'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { fixtureBars } from '@/test/candles'
import preview from '../../../../../.storybook/preview'

import type { LevelLabel, Point, SpotLabel } from './types'

/*
 * The label layer on its own, fed with made-up prices: no layer of the app uses it yet.
 */

/** Where a level lies, as a share of the last close. */
type Spec = [
  id: string,
  kind: LevelLabel['kind'],
  share: number,
  text: string,
  short: string,
  tone: LevelLabel['tone'],
  rank: number,
  more?: Partial<LevelLabel>,
]

/** A level of one's own position: never dropped. */
const own = (...[id, kind, share, text, short, tone, rank, more]: Spec): Spec => [
  id,
  kind,
  share,
  text,
  short,
  tone,
  rank,
  { ...more, keep: true },
]

const OWN: Spec[] = [
  own('liq', 'own', 0.93, 'Your liquidation', 'Liquidation', 'invalidation', 1, { line: 'dotted' }),
  own('stop', 'own', 0.979, 'Your stop', 'Your stop', 'invalidation', 2, { line: 'dashed' }),
  own('entry', 'own', 0.996, 'Your entry, long 0.12 BTC', 'Your entry', 'bull', 3, {
    line: 'solid',
  }),
  own('tp', 'own', 1.03, 'Your take profit', 'Take profit', 'target', 8, {
    line: 'dashed',
    fold: true,
  }),
]

const CROWD: Spec[] = [
  ...OWN,
  [
    'tp2',
    'own',
    1.033,
    'Your take profit',
    'Take profit',
    'target',
    8,
    { line: 'dashed', fold: true },
  ],
  ['plan-stop', 'plan', 0.972, '≈ Plan stop', '≈ Plan stop', 'invalidation', 4, { line: 'solid' }],
  ['plan-entry', 'plan', 0.991, '≈ Plan entry', '≈ Plan entry', 'bull', 5, { line: 'solid' }],
  ['inv', 'count', 0.967, 'Invalid below', 'Invalid below', 'invalidation', 6, { line: 'dashed' }],
  ['now', 'price', 1, 'Price now', 'Price now', 'bull', 7],
  ['t1', 'count', 1.19, 'Target 1', 'Target 1', 'target', 9, { line: 'dashed' }],
  ['plan-t1', 'plan', 1.041, '≈ Plan target 1, 2.0R', '≈ Plan target 1', 'target', 9],
  [
    'road',
    'roadmap',
    1.055,
    'Road map cancelled above',
    'Cancelled above',
    'invalidation',
    11,
    { line: 'dashed' },
  ],
]

const FAR: Spec[] = [
  ...OWN.filter(([id]) => id !== 'liq' && id !== 'tp'),
  ['liq', 'own', 0.1, 'Your liquidation', 'Liquidation', 'invalidation', 1, { keep: true }],
  ['tp', 'own', 3.2, 'Your take profit', 'Take profit', 'target', 8, { keep: true }],
  ['t1', 'count', 1.3, 'Target 1', 'Target 1', 'target', 9, { line: 'dashed' }],
  ['inv', 'count', 0.7, 'Invalid below', 'Invalid below', 'invalidation', 6, { line: 'dashed' }],
  ['old', 'count', 0.02, 'Target 3', 'Target 3', 'target', 13],
  ['now', 'price', 1, 'Price now', 'Price now', 'bull', 7],
]

/** A position's levels, its side in every name; two positions never share a label. */
const side = (group: 'long' | 'short', shares: readonly [number, number, number, number]) => {
  const Side = group === 'long' ? 'Long' : 'Short'
  const [liq, stop, entry, tp] = shares
  const more = (line: LevelLabel['line']) => ({ group, line })
  return [
    own('liq-' + group, 'own', liq, `${Side} liquidation`, `${Side} liq.`, 'invalidation', 1, {
      ...more('dotted'),
    }),
    own('stop-' + group, 'own', stop, `${Side} stop`, `${Side} stop`, 'invalidation', 2, {
      ...more('dashed'),
    }),
    own(
      'entry-' + group,
      'own',
      entry,
      `${Side} entry, 0.12 BTC`,
      `${Side} entry`,
      group === 'long' ? 'bull' : 'bear',
      3,
      { ...more('solid') },
    ),
    own('tp-' + group, 'own', tp, `${Side} take profit`, `${Side} TP`, 'target', 8, {
      ...more('dashed'),
    }),
  ]
}

const TWO: Spec[] = [
  ...side('long', [0.93, 0.979, 0.996, 1.03]),
  ...side('short', [1.07, 1.022, 1.008, 0.965]),
  ['now', 'price', 1, 'Price now', 'Price now', 'bull', 7],
]

const levelsOf = (specs: readonly Spec[], close: number): LevelLabel[] =>
  specs.map(([id, kind, share, text, short, tone, rank, more]) => ({
    id,
    kind,
    price: close * share,
    text,
    short,
    tone,
    rank,
    ...more,
  }))

function Feed({ bars, specs, spots }: { bars: readonly Bar[]; specs: Spec[]; spots: boolean }) {
  const { chart, candles } = useChart()
  const close = bars.at(-1)!.close
  const levels = useMemo(() => levelsOf(specs, close), [specs, close])

  const marks = useMemo((): SpotLabel[] => {
    if (!spots) return []
    const x = (bar: Bar) => chart.timeScale().timeToCoordinate(bar.time as UTCTimestamp) ?? NaN
    const at = (bar: Bar, price: number): Point => ({
      x: x(bar),
      y: candles.priceToCoordinate(price) ?? NaN,
    })
    const around =
      (bar: Bar, price: number, up: boolean): SpotLabel['places'] =>
      (w, h) => {
        const p = at(bar, price)
        const s = up ? -1 : 1
        return [
          { x: p.x - w / 2, y: p.y + s * 18 - h / 2 },
          { x: p.x - w / 2, y: p.y + s * 40 - h / 2 },
          { x: p.x - w - 8, y: p.y + s * 14 - h / 2 },
          { x: p.x + 8, y: p.y + s * 14 - h / 2 },
          { x: p.x - w - 40, y: p.y + s * 52 - h / 2 },
        ]
      }
    const bar = (back: number) => bars.at(-back)!
    const wave = (n: number, back: number, up: boolean, hollow = false): SpotLabel => {
      const price = up ? bar(back).high : bar(back).low
      return {
        id: `w${n}`,
        text: `(${n})`,
        tone: 'scenario-1',
        look: hollow ? 'hollow' : 'pill',
        rank: 10 + back / 1000,
        places: around(bar(back), price, up),
        leader: () => at(bar(back), price),
      }
    }
    const bottom = (id: string, back: number, text: string, rank: number): SpotLabel => ({
      id,
      text,
      tone: 'muted',
      rank,
      places: (w, h) => {
        const height = chart.paneSize(0).height
        const p = x(bar(back))
        return [
          { x: p - w / 2, y: height - h - 4 },
          { x: p - w / 2, y: height - 2 * h - 10 },
        ]
      },
    })
    const merge = (all: readonly SpotLabel[]) => ({
      text: `Counts ${all.map((l) => l.id.slice(1)).join(', ')} also end here`,
      short: `Counts ${all.map((l) => l.id.slice(1)).join(', ')}`,
    })
    const other = (rank: number): SpotLabel => ({
      id: `c${rank}`,
      text: `Count ${rank}`,
      tone: `scenario-${rank}` as SpotLabel['tone'],
      look: 'outline',
      rank: 14 + rank / 10,
      places: around(bar(6), bar(6).high, true),
      leader: () => at(bar(6), bar(6).high),
      mergeKey: 'ends',
      merge,
    })
    const gap = (id: string, back: number, share: number, text: string): SpotLabel => ({
      id,
      text,
      short: 'CME gap',
      tone: 'gap-cme',
      rank: 12,
      places: around(bar(back), close * share, false),
    })
    return [
      wave(1, 34, true),
      wave(2, 18, false),
      wave(3, 5, true, true),
      other(2),
      other(3),
      other(4),
      other(5),
      gap('gap-a', 26, 0.985, 'CME gap 17 Dec, 49% filled'),
      gap('gap-b', 70, 0.94, 'CME gap 28 Sept, 72% filled'),
      bottom('jobs', 90, 'Jobs report', 15),
      bottom('cpi', 58, 'Inflation (CPI)', 15.1),
      bottom('fed', 30, 'Fed decision', 15.2),
      bottom('news', 8, '31 news', 15.3),
      bottom('jobs-2', 6, 'Jobs report', 15.4),
    ]
  }, [spots, bars, chart, candles, close])

  // Without the time axis the pane is the whole height; the library may also cut a date at its
  // left end, which is not this layer's text.
  useEffect(() => chart.applyOptions({ timeScale: { visible: false } }), [chart])

  useLevels('story', levels)
  useSpots('story', marks)
  return null
}

interface Props {
  specs?: Spec[]
  spots?: boolean
  width?: number
  height?: number
  /** The last close; the bars are scaled to it. */
  last?: number
  decimals?: number
}

function Labelled({ specs = CROWD, spots = true, width, height = 640, last, decimals = 2 }: Props) {
  const bars = useMemo(() => {
    const made = fixtureBars({ count: 300, tf: '1d' })
    if (last === undefined) return made
    const factor = last / made.at(-1)!.close
    return made.map((b) => ({
      ...b,
      open: b.open * factor,
      high: b.high * factor,
      low: b.low * factor,
      close: b.close * factor,
    }))
  }, [last])
  const [live] = useState(createLiveTailStore)
  return (
    <div style={{ width: width ?? '100%', maxWidth: '100%', height }}>
      <PriceChart
        name="BTCUSDT Binance spot"
        decimals={decimals}
        tickSize={10 ** -decimals}
        timeframe="1d"
        candles={{
          key: 'labels',
          status: 'success',
          history: bars,
          recent: [],
          hasOlder: false,
          loadOlder: () => {},
        }}
        live={live}
        panes={{ volume: false, rsi: false, macd: false }}
        liveLabel="Prices update every minute."
      >
        <Feed bars={bars} specs={specs} spots={spots} />
      </PriceChart>
    </div>
  )
}

const meta = preview.meta({
  title: 'Chart/Label layer',
  component: Labelled,
  parameters: { layout: 'fullscreen' },
})

/** More levels and marks than the pane has room for at their own heights. */
export const Crowded = meta.story({})
export const Phone = meta.story({ args: { width: 390, height: 600 } })
/** A price pane of 120 px: own stop and liquidation stay. */
export const LowPane = meta.story({ args: { height: 120, specs: OWN, spots: false } })
export const FarLevels = meta.story({ args: { specs: FAR, spots: false } })
export const TinyPrices = meta.story({ args: { last: 0.00001234, decimals: 8 } })
export const HugePrices = meta.story({ args: { last: 1_234_567.89 } })
export const TwoPositions = meta.story({ args: { specs: TWO, spots: false } })
export const TwoPositionsPhone = meta.story({
  args: { specs: TWO, spots: false, width: 390, height: 600 },
})
