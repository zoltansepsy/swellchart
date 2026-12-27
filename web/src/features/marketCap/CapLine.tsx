import { useState } from 'react'

import type { CapTimeframe } from '@/features/marketCap/api'
import { periodName, trillions, type Point } from '@/features/marketCap/series'

const WIDTH = 1000
const HEIGHT = 300
const PAD = 6

/** A line of its own (not the price chart): samples have no open, high, low or volume. */
export function CapLine({
  parts,
  tf,
  name,
}: {
  parts: Point[][]
  tf: CapTimeframe
  /** What the line is of: "Total" or "Without Bitcoin". */
  name: string
}) {
  const points = parts.flat()
  // The newest, until another is picked.
  const [picked, setPicked] = useState<number | null>(null)
  const index = Math.max(
    0,
    picked === null ? points.length - 1 : points.findIndex((p) => p.t === picked),
  )
  const point = points[index]!
  const first = points[0]!.t
  const span = points.at(-1)!.t - first
  const low = Math.min(...points.map((p) => p.usd))
  const high = Math.max(...points.map((p) => p.usd))
  const x = (t: number) => (span === 0 ? WIDTH / 2 : ((t - first) / span) * WIDTH)
  const y = (usd: number) =>
    high === low ? HEIGHT / 2 : HEIGHT - PAD - ((usd - low) / (high - low)) * (HEIGHT - 2 * PAD)
  const said = `${periodName(point.t, tf)}: ${trillions(point.usd)}`
  return (
    <figure className="flex flex-col gap-2">
      <p data-testid="cap-value" className="price text-sm">
        {name}, {said}
      </p>
      <p className="price text-xs text-muted-foreground">Highest shown: {trillions(high)}</p>
      <svg
        role="img"
        aria-label={`${name}: line of ${points.length} samples`}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio="none"
        className="h-64 w-full text-primary"
      >
        <line
          x1={x(point.t)}
          x2={x(point.t)}
          y1={0}
          y2={HEIGHT}
          stroke="var(--border)"
          vectorEffect="non-scaling-stroke"
        />
        {parts.map((part) => (
          <path
            key={part[0]!.t}
            data-testid="cap-part"
            // A part of one sample is a dot: a line of no length with round ends.
            d={
              part.length === 1
                ? `M${x(part[0]!.t)} ${y(part[0]!.usd)}h0`
                : part.map((p, i) => `${i ? 'L' : 'M'}${x(p.t)} ${y(p.usd)}`).join('')
            }
            fill="none"
            stroke="currentColor"
            strokeWidth={part.length === 1 ? 6 : 2}
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        ))}
      </svg>
      <p className="price text-xs text-muted-foreground">Lowest shown: {trillions(low)}</p>
      <div className="price flex flex-wrap justify-between gap-2 text-xs text-muted-foreground">
        <span>From {periodName(first, tf)}</span>
        <span>To {periodName(points.at(-1)!.t, tf)}</span>
      </div>
      {points.length > 1 && (
        <input
          type="range"
          className="h-10 w-full"
          aria-label="Pick a time on the line"
          aria-valuetext={said}
          min={0}
          max={points.length - 1}
          value={index}
          onChange={(e) => {
            const at = Number(e.target.value)
            setPicked(at === points.length - 1 ? null : points[at]!.t)
          }}
        />
      )}
    </figure>
  )
}
