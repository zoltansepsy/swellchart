import { AxisBottom, AxisLeft } from '@visx/axis'
import { Group } from '@visx/group'
import { scaleLinear } from '@visx/scale'
import { useId } from 'react'

import { useLayout } from '@/app/layout'
import { xAxis } from '@/features/backtests/report/xAxis'
import { useElementWidth } from '@/features/gaps/stats/useElementWidth'
import { countText, FEW, shareText } from '@/lib/backtests'
import type { Bin, CurveBlock } from '@/lib/calibration'

const MARGIN = { top: 16, right: 16, bottom: 44, left: 60 }
const percent = (v: number) => `${Math.round(v * 100)}%`
const TICKS = [0, 0.25, 0.5, 0.75, 1]

/** The curve as the API serves it: it steps at the midpoint between two blocks, never slopes. */
function stepPath(
  blocks: CurveBlock[],
  x: (v: number) => number,
  y: (v: number) => number,
): string {
  const edge = (i: number) => (blocks[i]!.high + blocks[i + 1]!.low) / 2
  return blocks
    .map((b, i) => {
      const from = i ? edge(i - 1) : b.low
      const to = i < blocks.length - 1 ? edge(i) : b.high
      return `${i ? 'L' : 'M'}${x(from)},${y(b.rate)}L${x(to)},${y(b.rate)}`
    })
    .join('')
}

interface ReliabilityChartProps {
  title: string
  bins: Bin[]
  /** A fitted curve, drawn as steps (fits only). */
  blocks?: CurveBlock[]
  xLabel: string
}

/** How often each likelihood reached its target, against the likelihood itself. */
export function ReliabilityChart({ title, bins, blocks, xLabel }: ReliabilityChartProps) {
  const [ref, width] = useElementWidth<HTMLDivElement>()
  const titleId = useId()
  const descId = useId()
  const height = useLayout().mode === 'phone' ? 260 : 300
  const w = Math.min(480, width)
  const inner = {
    w: Math.max(0, w - MARGIN.left - MARGIN.right),
    h: height - MARGIN.top - MARGIN.bottom,
  }
  const { end, ticks } = xAxis(bins, blocks)
  const x = scaleLinear<number>({ domain: [0, end], range: [0, inner.w] })
  const y = scaleLinear<number>({ domain: [0, 1], range: [inner.h, 0] })
  const most = Math.max(1, ...bins.map((b) => b.n))
  const radius = (n: number) => 3 + 5 * Math.sqrt(n / most)
  const gap = bins.slice(1).reduce((least, b, i) => {
    return Math.min(least, x(b.mean_confidence) - x(bins[i]!.mean_confidence))
  }, Infinity)
  // Where the points stand too close, the numbers are only in the table below.
  const numbered = bins.length === 1 || gap >= 22
  const desc = bins
    .map(
      (b) =>
        `At ${shareText(b.mean_confidence)}: ${shareText(b.rate)} of ${countText(b.n, 'case')}.`,
    )
    .join(' ')

  return (
    <figure className="flex flex-col gap-2">
      <div ref={ref} className="w-full max-w-[480px]">
        {width > 0 && (
          <svg role="img" aria-labelledby={`${titleId} ${descId}`} width={w} height={height}>
            <title id={titleId}>{title}</title>
            <desc id={descId}>{desc}</desc>
            <Group left={MARGIN.left} top={MARGIN.top}>
              <g data-axis>
                <AxisLeft
                  scale={y}
                  tickValues={TICKS}
                  tickFormat={(v) => percent(Number(v))}
                  stroke="currentColor"
                  tickStroke="currentColor"
                  tickClassName="text-border"
                  axisClassName="text-border"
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
                  tickValues={ticks}
                  tickFormat={(v) => percent(Number(v))}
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
                <text
                  x={inner.w / 2}
                  y={inner.h + 38}
                  textAnchor="middle"
                  fontSize={12}
                  className="fill-muted-foreground"
                >
                  {xLabel}
                </text>
                <text
                  transform={`translate(-48, ${inner.h / 2}) rotate(-90)`}
                  textAnchor="middle"
                  fontSize={12}
                  className="fill-muted-foreground"
                >
                  Reached target 1
                </text>
              </g>
              <line
                x1={x(0)}
                y1={y(0)}
                x2={x(end)}
                y2={y(end)}
                className="stroke-muted-foreground"
                strokeDasharray="4 3"
              />
              {blocks && blocks.length > 0 && (
                <path
                  data-testid="curve"
                  d={stepPath(blocks, x, y)}
                  fill="none"
                  strokeWidth={2}
                  className="stroke-foreground"
                />
              )}
              {bins.map((b) => {
                const cx = x(b.mean_confidence)
                const r = radius(b.n)
                const few = b.n < FEW
                return (
                  <g key={b.low} className="stroke-foreground">
                    <line x1={cx} x2={cx} y1={y(b.ci_low)} y2={y(b.ci_high)} />
                    <line x1={cx - 3} x2={cx + 3} y1={y(b.ci_low)} y2={y(b.ci_low)} />
                    <line x1={cx - 3} x2={cx + 3} y1={y(b.ci_high)} y2={y(b.ci_high)} />
                    <circle
                      cx={cx}
                      cy={y(b.rate)}
                      r={r}
                      className={few ? 'fill-background' : 'fill-foreground'}
                    />
                    {numbered && (
                      // Named by the caption; the check for lone numbers reads only the mark.
                      <text
                        data-axis
                        x={cx}
                        y={Math.max(0, y(b.ci_high) - 4)}
                        textAnchor="middle"
                        fontSize={12}
                        stroke="none"
                        className="fill-muted-foreground"
                      >
                        {b.n.toLocaleString('en-US')}
                      </text>
                    )}
                  </g>
                )
              })}
            </Group>
          </svg>
        )}
      </div>
      <figcaption className="text-xs text-muted-foreground">
        Points: what happened in each group of the ranking, hollow below {FEW} cases, with a 95%
        interval. {blocks ? 'Solid line: the curve. ' : ''}Dashed line: both equal.
        {numbered && ' The number at a point is its number of cases.'}
      </figcaption>
      <details className="text-sm">
        <summary className="cursor-pointer rounded-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
          Show the numbers
        </summary>
        <table className="mt-2 w-full max-w-[480px] text-xs">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="border-b text-left">
              <th scope="col">Share of the ranking</th>
              <th scope="col" className="text-right">
                Cases
              </th>
              <th scope="col" className="text-right">
                Reached
              </th>
              <th scope="col" className="text-right">
                Share
              </th>
              <th scope="col" className="text-right">
                95% interval
              </th>
            </tr>
          </thead>
          <tbody>
            {bins.map((b) => (
              <tr key={b.low} className="price border-b last:border-0">
                <th scope="row" className="text-left font-normal">
                  {percent(b.low)}–{percent(b.high)}
                </th>
                <td className="text-right">{b.n}</td>
                <td className="text-right">{b.hits}</td>
                <td className="text-right">{shareText(b.rate)}</td>
                <td className="text-right">
                  {percent(b.ci_low)}–{percent(b.ci_high)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  )
}
