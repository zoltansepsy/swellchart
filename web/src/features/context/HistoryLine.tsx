import { historySentence } from '@/features/context/readings'
import type { MarketPoint } from '@/lib/marketContext'

const WIDTH = 100
const HEIGHT = 20

/** The last 30 days of a reading, with a thin line at their mean. */
export function HistoryLine({
  history,
  mean,
  format,
}: {
  history: MarketPoint[]
  mean: number
  format: (value: number) => string
}) {
  if (history.length < 2) return null
  const times = history.map((p) => Date.parse(p.ts))
  const values = [mean, ...history.map((p) => p.value)]
  const [low, high] = [Math.min(...values), Math.max(...values)]
  const [first, last] = [times[0]!, times.at(-1)!]
  const x = (t: number) => ((t - first) / (last - first || 1)) * WIDTH
  // One unit of air above and below, so the stroke is not cut.
  const y = (v: number) =>
    high === low ? HEIGHT / 2 : 1 + ((high - v) / (high - low)) * (HEIGHT - 2)
  return (
    <>
      <svg
        aria-hidden
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio="none"
        className="h-5 w-full text-muted-foreground"
        fill="none"
        stroke="currentColor"
      >
        <line
          x1={0}
          x2={WIDTH}
          y1={y(mean)}
          y2={y(mean)}
          strokeOpacity={0.5}
          strokeDasharray="3 3"
          vectorEffect="non-scaling-stroke"
        />
        <polyline
          points={history.map((p, i) => `${x(times[i]!)},${y(p.value)}`).join(' ')}
          strokeWidth={1.25}
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <span className="text-xs text-muted-foreground">last 30 days, dashed: average</span>
      <span className="sr-only">{historySentence(history, mean, format)}</span>
    </>
  )
}
