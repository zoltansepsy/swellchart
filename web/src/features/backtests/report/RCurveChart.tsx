import { AxisBottom, AxisLeft } from '@visx/axis'
import { curveStepAfter } from '@visx/curve'
import { Group } from '@visx/group'
import { scaleLinear, scaleUtc } from '@visx/scale'
import { LinePath } from '@visx/shape'
import { useId, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { useElementWidth } from '@/features/gaps/stats/useElementWidth'
import {
  curveSentence,
  missingBands,
  nearest,
  thinOut,
  type CurvePoint,
} from '@/features/backtests/report/curve'
import { TIMES_RISK } from '@/features/backtests/words'
import { dayText, rText, countText } from '@/lib/backtests'
import { TEST_START } from '@/lib/calibration'

const MARGIN = { top: 20, right: 16, bottom: 44, left: 60 }
const DAY_MS = 86_400_000
/** Width the label "range ends" needs left of its line. */
const END_LABEL_ROOM = 74
/** Room a date on the axis needs. */
const TICK_ROOM = 44

/** Ticks at the start of each year, or quarter for a short range. */
function timeTicks(start: number, end: number): { value: number; label: string }[] {
  const months = (end - start) / (30.4 * DAY_MS)
  const step = months > 18 ? 12 : 3
  const out: { value: number; label: string }[] = []
  const first = new Date(start)
  let year = first.getUTCFullYear()
  let month = step === 12 ? 0 : Math.floor(first.getUTCMonth() / 3) * 3
  while (Date.UTC(year, month, 1) <= end) {
    const value = Date.UTC(year, month, 1)
    if (value >= start) {
      out.push({
        value,
        label:
          step === 12
            ? String(year)
            : new Intl.DateTimeFormat('en-GB', {
                timeZone: 'UTC',
                month: 'short',
                year: '2-digit',
              }).format(value),
      })
    }
    month += step
    if (month >= 12) {
      month -= 12
      year += 1
    }
  }
  return out
}

/** Line segments by whether the trades are priced on the wave series, each joined to the last. */
function segments(points: readonly CurvePoint[]) {
  const out: { proxy: boolean; points: CurvePoint[] }[] = []
  for (const p of points) {
    const last = out.at(-1)
    if (last && last.proxy === p.proxy) last.points.push(p)
    else out.push({ proxy: p.proxy, points: last ? [last.points.at(-1)!, p] : [p] })
  }
  return out
}

interface RCurveChartProps {
  points: CurvePoint[]
  /** The run's range, `end` exclusive. */
  start: string
  end: string
  missingMonths: string[]
  height: number
}

export function RCurveChart({ points, start, end, missingMonths, height }: RCurveChartProps) {
  const [ref, width] = useElementWidth<HTMLDivElement>()
  const titleId = useId()
  const descId = useId()
  const [hover, setHover] = useState<CurvePoint | null>(null)
  const from = Date.parse(start)
  const rangeEnd = Date.parse(end)
  // A trade is followed past the range that opened it: the axis reaches the last exit.
  const lastExit = points.at(-1)?.t ?? rangeEnd
  const to = Math.max(rangeEnd, lastExit)
  const inner = {
    w: Math.max(0, width - MARGIN.left - MARGIN.right),
    h: height - MARGIN.top - MARGIN.bottom,
  }
  const x = scaleUtc<number>({ domain: [new Date(from), new Date(to)], range: [0, inner.w] })
  const at = (t: number) => x(new Date(t))
  const totals = points.map((p) => p.total)
  const y = scaleLinear<number>({
    domain: [Math.min(0, ...totals), Math.max(0, ...totals)],
    range: [inner.h, 0],
    nice: true,
  })
  const split = Date.parse(TEST_START)
  const testLine = split > from && split < to ? at(split) : null
  const all = timeTicks(from, to)
  // Every second or third date where there is no room for all.
  const every = Math.max(1, Math.ceil((all.length * TICK_ROOM) / Math.max(TICK_ROOM, inner.w)))
  const ticks = all.filter((_, i) => i % every === 0)
  // The line stays level up to the end of the range, when no trade closed that late.
  const level: CurvePoint = {
    t: rangeEnd,
    r: 0,
    total: points.at(-1)?.total ?? 0,
    n: points.length,
    proxy: points.at(-1)?.proxy ?? false,
  }
  const drawn = [
    { t: from, r: 0, total: 0, n: 0, proxy: points[0]?.proxy ?? false },
    ...thinOut(points, (t) => Math.floor(at(t))),
    ...(rangeEnd > lastExit ? [level] : []),
  ]
  const shown = hover ?? points.at(-1) ?? null
  const readout = shown
    ? `${dayText(shown.t)}: ${rText(shown.total)} times the risk after ${countText(shown.n, 'closed trade')}`
    : ''

  const move = (event: PointerEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    setHover(nearest(points, x.invert(event.clientX - box.left).getTime()))
  }

  const step = (event: KeyboardEvent) => {
    const i = (shown?.n ?? 1) - 1
    const next = {
      ArrowLeft: i - 1,
      ArrowDown: i - 1,
      ArrowRight: i + 1,
      ArrowUp: i + 1,
      PageDown: i - 10,
      PageUp: i + 10,
      Home: 0,
      End: points.length - 1,
    }[event.key]
    if (next === undefined) return
    event.preventDefault()
    setHover(points[Math.min(points.length - 1, Math.max(0, next))] ?? null)
  }

  return (
    <figure className="flex flex-col gap-1">
      {/* The readout is also the way through the trades by keyboard. */}
      <p
        role="slider"
        tabIndex={0}
        aria-label="Trade on the curve"
        aria-valuemin={1}
        aria-valuemax={points.length}
        aria-valuenow={shown?.n ?? 0}
        aria-valuetext={readout}
        onKeyDown={step}
        onBlur={() => setHover(null)}
        className="price self-start rounded-sm text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {readout}
      </p>
      <div ref={ref} className="w-full">
        {width > 0 && (
          <svg role="img" aria-labelledby={`${titleId} ${descId}`} width={width} height={height}>
            <title id={titleId}>Running total in times the risk</title>
            <desc id={descId}>{curveSentence(points, rangeEnd)}</desc>
            <Group left={MARGIN.left} top={MARGIN.top}>
              {testLine !== null && (
                <g>
                  <rect
                    x={testLine}
                    y={0}
                    width={inner.w - testLine}
                    height={inner.h}
                    className="fill-muted"
                    opacity={0.4}
                  />
                  <line
                    x1={testLine}
                    x2={testLine}
                    y1={-14}
                    y2={inner.h}
                    className="stroke-border"
                  />
                  <text
                    x={testLine - 4}
                    y={-6}
                    textAnchor="end"
                    fontSize={12}
                    className="fill-muted-foreground"
                  >
                    before 2025
                  </text>
                  <text x={testLine + 4} y={-6} fontSize={12} className="fill-muted-foreground">
                    {inner.w - testLine > 130 ? '2025 on: test years' : 'test years'}
                  </text>
                </g>
              )}
              {missingBands(missingMonths).map((band) => {
                const left = at(Math.max(from, band.from))
                const size = at(Math.min(to, band.to)) - left
                if (size <= 0) return null
                return (
                  <g key={band.from}>
                    <rect
                      x={left}
                      y={0}
                      width={size}
                      height={inner.h}
                      className="fill-muted"
                      opacity={0.8}
                    />
                    {size >= 56 && (
                      <text
                        x={left + size / 2}
                        y={12}
                        textAnchor="middle"
                        fontSize={12}
                        className="fill-muted-foreground"
                      >
                        no data
                      </text>
                    )}
                  </g>
                )
              })}
              {lastExit >= rangeEnd && (
                <g>
                  <line
                    x1={at(rangeEnd)}
                    x2={at(rangeEnd)}
                    y1={0}
                    y2={inner.h}
                    className="stroke-muted-foreground"
                    strokeDasharray="2 3"
                  />
                  <text
                    x={at(rangeEnd) + (at(rangeEnd) < END_LABEL_ROOM ? 4 : -4)}
                    y={inner.h - 6}
                    textAnchor={at(rangeEnd) < END_LABEL_ROOM ? 'start' : 'end'}
                    fontSize={12}
                    className="fill-muted-foreground"
                  >
                    range ends
                  </text>
                </g>
              )}
              <line x1={0} x2={inner.w} y1={y(0)} y2={y(0)} className="stroke-border" />
              <g data-axis>
                <text
                  transform={`translate(-48, ${inner.h / 2}) rotate(-90)`}
                  textAnchor="middle"
                  fontSize={12}
                  className="fill-muted-foreground"
                >
                  Total, {TIMES_RISK}
                </text>
                <text
                  x={inner.w / 2}
                  y={inner.h + 38}
                  textAnchor="middle"
                  fontSize={12}
                  className="fill-muted-foreground"
                >
                  Date the trade closed
                </text>
                <AxisLeft
                  scale={y}
                  numTicks={5}
                  tickFormat={(v) => String(Number(v))}
                  hideAxisLine
                  hideTicks
                  tickLabelProps={{
                    className: 'fill-muted-foreground',
                    fontSize: 12,
                    textAnchor: 'end',
                    dx: -4,
                    dy: 3,
                  }}
                />
                <AxisBottom
                  top={inner.h}
                  scale={x}
                  tickValues={ticks.map((t) => new Date(t.value))}
                  tickFormat={(v) => ticks.find((t) => t.value === +v)?.label ?? ''}
                  stroke="currentColor"
                  tickStroke="currentColor"
                  tickClassName="text-border"
                  axisClassName="text-border"
                  tickLabelProps={{
                    className: 'fill-muted-foreground',
                    fontSize: 12,
                    textAnchor: 'middle',
                  }}
                />
              </g>
              {segments(drawn).map((segment, i) => (
                <LinePath
                  key={i}
                  data={segment.points}
                  x={(p) => at(p.t)}
                  y={(p) => y(p.total)}
                  curve={curveStepAfter}
                  fill="none"
                  strokeWidth={2}
                  strokeDasharray={segment.proxy ? '4 3' : undefined}
                  className="stroke-foreground"
                />
              ))}
              {hover && (
                <g>
                  <line
                    x1={at(hover.t)}
                    x2={at(hover.t)}
                    y1={0}
                    y2={inner.h}
                    className="stroke-muted-foreground"
                  />
                  <circle
                    cx={at(hover.t)}
                    cy={y(hover.total)}
                    r={3.5}
                    className="fill-foreground"
                  />
                </g>
              )}
              <rect
                width={inner.w}
                height={inner.h}
                fill="transparent"
                style={{ touchAction: 'pan-y' }}
                onPointerMove={move}
                onPointerDown={move}
                onPointerLeave={() => setHover(null)}
              />
            </Group>
          </svg>
        )}
      </div>
      <figcaption className="sr-only">Running total in times the risk</figcaption>
    </figure>
  )
}
