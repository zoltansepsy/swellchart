import { useState, type PointerEvent } from 'react'

import type { CapTimeframe } from '@/features/marketCap/api'
import {
  amount,
  axisDate,
  gridLabel,
  gridValues,
  LENGTH,
  periodName,
  stamp,
  type Point,
} from '@/features/marketCap/series'
import { cn } from '@/lib/utils'

const WIDTH = 1000
const HEIGHT = 300
const PAD = 6
/** Five dates under the line; a phone leaves out the second and fourth. */
const DATES = [0, 0.25, 0.5, 0.75, 1]

/** A line of its own (not the price chart): samples have no open, high, low or volume. */
export function CapLine({
  parts,
  tf,
  name,
  asOf,
}: {
  parts: Point[][]
  tf: CapTimeframe
  /** What the line is of: "Total" or "Without Bitcoin". */
  name: string
  /** When the answer was made, in milliseconds: a period that had not ended then is running. */
  asOf: number
}) {
  const points = parts.flat()
  // The newest, until another is picked.
  const [picked, setPicked] = useState<number | null>(null)
  const found = picked === null ? -1 : points.findIndex((p) => p.t === picked)
  const index = found === -1 ? points.length - 1 : found
  const point = points[index]!
  const first = points[0]!.t
  const span = points.at(-1)!.t - first
  const low = Math.min(...points.map((p) => p.usd))
  const high = Math.max(...points.map((p) => p.usd))
  const x = (t: number) => (span === 0 ? WIDTH / 2 : ((t - first) / span) * WIDTH)
  const y = (usd: number) =>
    high === low ? HEIGHT / 2 : HEIGHT - PAD - ((usd - low) / (high - low)) * (HEIGHT - 2 * PAD)
  const left = (t: number) => `${(x(t) / WIDTH) * 100}%`
  const top = (usd: number) => `${(y(usd) / HEIGHT) * 100}%`
  const grid = gridValues(low, high)
  const when = [
    periodName(point.t, tf),
    `last sample ${stamp(point.last)}`,
    ...(point.t + LENGTH[tf] > asOf ? ['still running'] : []),
  ]
  const said = `${when.join(', ')}: ${amount(point.usd)}`

  const pick = (at: number) => setPicked(at === points.length - 1 ? null : points[at]!.t)
  const pointAt = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const t = first + ((e.clientX - box.left) / (box.width || 1)) * span
    let near = 0
    points.forEach((p, i) => {
      if (Math.abs(p.t - t) < Math.abs(points[near]!.t - t)) near = i
    })
    pick(near)
  }

  return (
    <figure className="flex flex-col gap-2">
      <div data-testid="cap-value">
        <p className="text-sm">
          {name} <span className="price text-lg font-semibold">{amount(point.usd)}</span>
        </p>
        {/* Room for two lines where it may wrap, so that nothing moves under a finger. */}
        <p className="price min-h-8 text-xs text-muted-foreground sm:min-h-4">{when.join(' · ')}</p>
      </div>
      <p className="price text-xs text-muted-foreground">Highest shown: {amount(high)}</p>
      <div className="flex gap-2">
        <div aria-hidden className="price relative w-14 shrink-0 text-xs text-muted-foreground">
          {grid.map((v) => (
            <span key={v} className="absolute right-0 -translate-y-1/2" style={{ top: top(v) }}>
              {gridLabel(v)}
            </span>
          ))}
        </div>
        {/* Read on the line itself: move a mouse over it, or press and drag. */}
        <div
          data-testid="cap-plot"
          className="relative h-64 min-w-0 flex-1 touch-pan-y select-none"
          onPointerDown={pointAt}
          onPointerMove={(e) => {
            if (e.pointerType === 'mouse' || e.buttons > 0) pointAt(e)
          }}
        >
          <svg
            role="img"
            aria-label={`${name}: line of ${points.length} periods`}
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="size-full text-primary"
          >
            {grid.map((v) => (
              <line
                key={v}
                data-testid="cap-grid"
                x1={0}
                x2={WIDTH}
                y1={y(v)}
                y2={y(v)}
                stroke="var(--border)"
                vectorEffect="non-scaling-stroke"
              />
            ))}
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
          {/* Outside the stretched picture, so that the dot stays round. */}
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-0 w-px -translate-x-1/2 bg-foreground"
            style={{ left: left(point.t) }}
          />
          <span
            aria-hidden
            data-testid="cap-dot"
            className="pointer-events-none absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground"
            style={{ left: left(point.t), top: top(point.usd) }}
          />
        </div>
      </div>
      <div aria-hidden className="price relative ml-16 h-4 text-xs text-muted-foreground">
        {(span === 0 ? [0.5] : DATES).map((at, i) => (
          <span
            key={at}
            data-testid="cap-date"
            className={cn(
              'absolute whitespace-nowrap',
              at === 1 ? '-translate-x-full' : at > 0 && '-translate-x-1/2',
              i % 2 === 1 && 'max-sm:hidden',
            )}
            style={{ left: `${at * 100}%` }}
          >
            {axisDate(first + at * span, span)}
          </span>
        ))}
      </div>
      <p className="price text-xs text-muted-foreground">Lowest shown: {amount(low)}</p>
      {points.length > 1 && (
        <input
          type="range"
          className="h-10 w-full"
          aria-label="Pick a time on the line"
          aria-valuetext={said}
          min={0}
          max={points.length - 1}
          value={index}
          onChange={(e) => pick(Number(e.target.value))}
        />
      )}
    </figure>
  )
}
