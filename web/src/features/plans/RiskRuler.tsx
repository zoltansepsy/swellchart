import { Fragment, useMemo } from 'react'

import { useElementWidth } from '@/features/gaps/stats/useElementWidth'
import {
  NARROWEST_WIDTH,
  rulerModel,
  type MarkKey,
  type RulerMark,
  type RulerSpan,
} from '@/features/plans/ruler'
import type { Plan } from '@/lib/plans'
import type { Side } from '@/lib/sizing'
import { cn } from '@/lib/utils'

const LANE_TOP = ['top-0', 'top-[44px]'] as const

/** "Target 3 not named here, see below": for the names a narrow ruler has no room for. */
function unnamedText(marks: readonly RulerMark[]): string | null {
  const numbers = marks.filter((m) => m.lane === null).map((m) => m.key.slice(1))
  if (numbers.length === 0) return null
  numbers.sort()
  const list =
    numbers.length === 1
      ? `Target ${numbers[0]}`
      : `Targets ${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`
  return `${list} not named here, see below`
}

/** From a mark to its name: up or down to the name's row, then along to the name. */
function Tick({ mark, width, className }: { mark: RulerMark; width: number; className: string }) {
  const above = mark.lane === 0
  const x = mark.x * width
  const near = Math.min(Math.max(x, mark.start + 4), mark.start + mark.width - 4)
  return (
    <>
      <div
        data-tick={mark.key}
        className={cn('absolute h-1.5 border-l', above ? 'top-4' : 'top-[38px]', className)}
        style={{ left: x }}
      />
      {Math.abs(near - x) >= 1 && (
        <div
          className={cn('absolute border-t', above ? 'top-4' : 'top-[43px]', className)}
          style={{ left: Math.min(x, near), width: Math.abs(near - x) }}
        />
      )}
    </>
  )
}

const LINE: Record<'bull' | 'bear' | 'invalidation' | 'target', string> = {
  bull: 'border-bull',
  bear: 'border-bear',
  invalidation: 'border-invalidation',
  target: 'border-target',
}

const pct = (x: number) => `${x * 100}%`
const spanStyle = ({ x1, x2 }: RulerSpan) => ({ left: pct(x1), width: pct(x2 - x1) })

function tone(key: MarkKey, side: Side) {
  if (key === 'liq' || key === 'stop') return 'invalidation'
  if (key === 'entry') return side === 'long' ? 'bull' : 'bear'
  return 'target'
}

const TEXT = {
  bull: 'text-bull',
  bear: 'text-bear',
  invalidation: 'text-invalidation',
  target: 'text-target',
} as const

/**
 * The plan's levels in true proportion, loss side to profit side (a far liquidation is off scale,
 * behind a break mark). One image with one sentence for screen readers; every level is also in the
 * card's text.
 */
export function RiskRuler({
  plan,
  decimals,
  className,
}: {
  plan: Plan
  decimals: number
  className?: string
}) {
  const [ref, measured] = useElementWidth<HTMLDivElement>()
  const width = measured || NARROWEST_WIDTH
  const model = useMemo(() => rulerModel(plan, decimals, width), [plan, decimals, width])
  const unnamed = unnamedText(model.marks)
  const long = model.side === 'long'
  const mark = (key: MarkKey) => model.marks.find((m) => m.key === key)

  return (
    <div className={cn('flex flex-col gap-0.5', className)}>
      <div ref={ref} role="img" aria-label={model.description} className="relative h-[60px] w-full">
        <div aria-hidden>
          <div className="absolute inset-x-0 top-[30px] h-px bg-border" />
          <div
            className="absolute top-[29px] border-t-2 border-dotted border-muted-foreground/60"
            style={spanStyle(model.liqGap)}
          />
          {model.zone && (
            <div
              data-span="zone"
              className={cn('absolute top-[22px] h-4', long ? 'bg-bull/15' : 'bg-bear/15')}
              style={spanStyle(model.zone)}
            />
          )}
          {model.targets.map((t, i) => (
            <div
              key={i}
              data-span="target"
              className="absolute top-[22px] h-4 border-x border-target bg-target/25"
              style={spanStyle(t)}
            />
          ))}
          <div
            className="absolute top-[27.5px] h-1.5 bg-invalidation/50"
            style={spanStyle(model.risk)}
          />
          {model.reward && (
            <div
              className="absolute top-[27.5px] h-1.5 bg-target/50"
              style={spanStyle(model.reward)}
            />
          )}
          {mark('liq') && (
            <div
              className="absolute top-[22px] h-4 -translate-x-1/2 border-l-2 border-dotted border-invalidation"
              style={{ left: pct(mark('liq')!.x) }}
            />
          )}
          <div
            className="absolute top-[22px] h-4 -translate-x-1/2 border-l-2 border-dashed border-invalidation"
            style={{ left: pct(mark('stop')!.x) }}
          />
          <div
            className={cn(
              'absolute top-[22px] h-4 -translate-x-1/2 border-l-2',
              long ? 'border-bull' : 'border-bear',
            )}
            style={{ left: pct(mark('entry')!.x) }}
          />
          {model.breakX !== null && (
            <span
              data-break
              className="absolute top-[21px] -translate-x-1/2 bg-card text-sm leading-[18px] text-muted-foreground"
              style={{ left: pct(model.breakX) }}
            >
              ⫽
            </span>
          )}
          {model.marks.map((m) => {
            if (m.lane === null) return null
            const color = tone(m.key, model.side)
            return (
              <Fragment key={m.key}>
                {m.tick && <Tick mark={m} width={width} className={LINE[color]} />}
                <span
                  data-mark={m.key}
                  className={cn(
                    'price absolute text-center text-xs leading-4 whitespace-nowrap',
                    LANE_TOP[m.lane],
                    TEXT[color],
                  )}
                  style={{ left: m.start, width: m.width }}
                >
                  {m.label}
                </span>
              </Fragment>
            )
          })}
        </div>
      </div>
      <div aria-hidden className="flex justify-between text-xs text-muted-foreground">
        <span>Loss</span>
        <span>Profit</span>
      </div>
      {unnamed && (
        <p aria-hidden className="text-xs text-muted-foreground">
          {unnamed}
        </p>
      )}
    </div>
  )
}
