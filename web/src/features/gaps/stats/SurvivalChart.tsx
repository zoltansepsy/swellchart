import { AxisBottom, AxisLeft } from '@visx/axis'
import { curveStepAfter } from '@visx/curve'
import { Group } from '@visx/group'
import { scaleLinear, scaleLog } from '@visx/scale'
import { LinePath } from '@visx/shape'
import { useId } from 'react'

import { formatDuration } from '@/features/gaps/format'
import {
  MIN_SECONDS,
  followUp,
  stepPoints,
  xDomain,
  xTicks,
  type SeriesTone,
  type SurvivalSeries,
} from '@/features/gaps/stats/model'
import { label } from '@/features/help/terms'
import { useElementWidth } from '@/features/gaps/stats/useElementWidth'

// Literal class names: Tailwind finds them by scanning the source.
const STROKE: Record<SeriesTone, string> = {
  'gap-cme': 'stroke-gap-cme',
  'gap-fvg': 'stroke-gap-fvg',
  bull: 'stroke-bull',
  bear: 'stroke-bear',
}
const BG: Record<SeriesTone, string> = {
  'gap-cme': 'bg-gap-cme',
  'gap-fvg': 'bg-gap-fvg',
  bull: 'bg-bull',
  bear: 'bg-bear',
}

const GUIDES: [number, string][] = [
  [86_400, '24 h'],
  [604_800, '7 d'],
  [2_592_000, '30 d'],
  [7_776_000, '90 d'],
]
/** What "90 d" at 12 px needs, with a little air. */
const GUIDE_ROOM = 36
/** The same for the centred names under the axis ("90d"). */
const TICK_ROOM = 32
const MARGIN = { top: 12, right: 16, bottom: 28, left: 44 }

function describe(s: SurvivalSeries): string {
  const g = s.group
  const median =
    g.median_seconds === null
      ? 'median not reached'
      : `median time to fill ${formatDuration(g.median_seconds)}`
  const day = g.rates.find((r) => r.horizon === '24h')?.rate
  return `${s.label} (${g.n} ${label('cases')}): ${median}${day === null || day === undefined ? '' : `; ${Math.round(day * 100)}% filled within 24 h`}.`
}

/** Kaplan–Meier "still open" step curves on a logarithmic time axis. */
export function SurvivalChart({
  series,
  height = 240,
}: {
  series: SurvivalSeries[]
  height?: number
}) {
  const [ref, width] = useElementWidth<HTMLDivElement>()
  const titleId = useId()
  const descId = useId()
  const domain = xDomain(series)
  const inner = {
    w: Math.max(0, width - MARGIN.left - MARGIN.right),
    h: height - MARGIN.top - MARGIN.bottom,
  }
  const x = scaleLog<number>({ domain, range: [0, inner.w] })
  const y = scaleLinear<number>({ domain: [0, 1], range: [inner.h, 0] })
  // On a narrow chart a tick too close to the one before keeps its mark and loses its name.
  const ticks = xTicks(domain).reduce<{ value: number; label: string }[]>((out, t) => {
    const last = out.filter((done) => done.label).at(-1)
    const room = !last || x(t.value) - x(last.value) >= TICK_ROOM
    out.push(room ? t : { ...t, label: '' })
    return out
  }, [])
  // A guide too close to the one before keeps its line and loses its name: the axis names it too.
  const guides = GUIDES.filter(([v]) => v <= domain[1]).reduce<
    { v: number; text: string; named: boolean; at: number }[]
  >((out, [v, text]) => {
    const last = out.filter((g) => g.named).at(-1)
    out.push({ v, text, at: x(v), named: !last || x(v) - last.at >= GUIDE_ROOM })
    return out
  }, [])

  return (
    <figure className="flex flex-col gap-2">
      <figcaption className="text-xs text-muted-foreground">
        Share of gaps still open, by time since they appeared
      </figcaption>
      <div ref={ref} className="w-full">
        {width > 0 && (
          <svg
            role="img"
            aria-labelledby={`${titleId} ${descId}`}
            width={width}
            height={height}
            className="overflow-visible"
          >
            <title id={titleId}>Share of gaps still open, by time since formation</title>
            <desc id={descId}>{series.map(describe).join(' ')}</desc>
            <Group left={MARGIN.left} top={MARGIN.top}>
              {guides.map(({ v, text, at, named }) => (
                <g key={v}>
                  <line
                    x1={at}
                    x2={at}
                    y1={0}
                    y2={inner.h}
                    className="stroke-border"
                    strokeDasharray="3 4"
                  />
                  {named && (
                    <text x={at + 3} y={10} className="fill-muted-foreground" fontSize={12}>
                      {text}
                    </text>
                  )}
                </g>
              ))}
              <g data-axis>
                <AxisLeft
                  scale={y}
                  tickValues={[0, 0.25, 0.5, 0.75, 1]}
                  tickFormat={(v) => `${Math.round(Number(v) * 100)}%`}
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
                  tickValues={ticks.map((t) => t.value)}
                  tickFormat={(v) => ticks.find((t) => t.value === Number(v))?.label ?? ''}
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
              {series.map((s) => {
                const points = stepPoints(s.group.curve ?? [])
                // The curve runs on at its last level to the end of its own follow-up, no further:
                // Kaplan–Meier says nothing past it.
                const last = points.at(-1)
                const end = Math.min(domain[1], followUp(s.group))
                if (last && last.x < end) points.push({ x: end, y: last.y })
                return (
                  <LinePath
                    key={s.key}
                    data={points}
                    x={(p) => x(Math.max(MIN_SECONDS, p.x))}
                    y={(p) => y(p.y)}
                    curve={curveStepAfter}
                    fill="none"
                    strokeWidth={2}
                    strokeOpacity={s.style.opacity}
                    strokeDasharray={s.style.dash}
                    className={STROKE[s.style.tone]}
                  />
                )
              })}
            </Group>
          </svg>
        )}
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {series.map((s) => (
          <li key={s.key} className="flex items-center gap-2">
            <span
              aria-hidden
              className={`h-0.5 w-4 ${BG[s.style.tone]}`}
              style={{
                opacity: s.style.opacity,
                ...(s.style.dash
                  ? { backgroundImage: 'none', borderTop: '2px dashed currentColor', height: 0 }
                  : {}),
              }}
            />
            <span className="text-foreground">{s.label}</span>
            <span className="price">
              {s.group.n} {label('cases')}
            </span>
          </li>
        ))}
      </ul>
    </figure>
  )
}
