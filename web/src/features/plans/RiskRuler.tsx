import { useMemo } from 'react'

import { labelWidth, rulerModel, type MarkKey, type RulerSpan } from '@/features/plans/ruler'
import type { Plan } from '@/lib/plans'
import type { Side } from '@/lib/sizing'
import { cn } from '@/lib/utils'

const LANE_TOP = ['top-0', 'top-[36px]', 'top-[52px]'] as const

const pct = (x: number) => `${x * 100}%`
const spanStyle = ({ x1, x2 }: RulerSpan) => ({ left: pct(x1), width: pct(x2 - x1) })

function tone(key: MarkKey, side: Side): string {
  if (key === 'liq' || key === 'stop') return 'text-invalidation'
  if (key === 'entry') return side === 'long' ? 'text-bull' : 'text-bear'
  return 'text-target'
}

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
  const model = useMemo(() => rulerModel(plan, decimals), [plan, decimals])
  const long = model.side === 'long'
  const mark = (key: MarkKey) => model.marks.find((m) => m.key === key)

  return (
    <div className={cn('flex flex-col gap-0.5', className)}>
      <div role="img" aria-label={model.description} className="relative h-[72px] w-full">
        <div aria-hidden>
          <div className="absolute inset-x-0 top-[26px] h-px bg-border" />
          <div
            className="absolute top-[25px] border-t-2 border-dotted border-muted-foreground/60"
            style={spanStyle(model.liqGap)}
          />
          {model.zone && (
            <div
              data-span="zone"
              className={cn('absolute top-[18px] h-4', long ? 'bg-bull/15' : 'bg-bear/15')}
              style={spanStyle(model.zone)}
            />
          )}
          {model.targets.map((t, i) => (
            <div
              key={i}
              data-span="target"
              className="absolute top-[18px] h-4 border-x border-target bg-target/25"
              style={spanStyle(t)}
            />
          ))}
          <div
            className="absolute top-[23.5px] h-1.5 bg-invalidation/50"
            style={spanStyle(model.risk)}
          />
          {model.reward && (
            <div
              className="absolute top-[23.5px] h-1.5 bg-target/50"
              style={spanStyle(model.reward)}
            />
          )}
          {mark('liq') && (
            <div
              className="absolute top-[18px] h-4 -translate-x-1/2 border-l-2 border-dotted border-invalidation"
              style={{ left: pct(mark('liq')!.x) }}
            />
          )}
          <div
            className="absolute top-[18px] h-4 -translate-x-1/2 border-l-2 border-dashed border-invalidation"
            style={{ left: pct(mark('stop')!.x) }}
          />
          <div
            className={cn(
              'absolute top-[18px] h-4 -translate-x-1/2 border-l-2',
              long ? 'border-bull' : 'border-bear',
            )}
            style={{ left: pct(mark('entry')!.x) }}
          />
          <span
            className={cn(
              'absolute top-[17px] -translate-x-1/2 text-[9px] leading-none',
              long ? 'text-bull' : 'text-bear',
            )}
            style={{ left: pct(mark('entry')!.x) }}
          >
            {long ? '▲' : '▼'}
          </span>
          {model.breakX !== null && (
            <span
              data-break
              className="absolute top-[17px] -translate-x-1/2 bg-card text-sm leading-[18px] text-muted-foreground"
              style={{ left: pct(model.breakX) }}
            >
              ⫽
            </span>
          )}
          {model.marks.map((m) => {
            const half = labelWidth(m.label) / 2
            return (
              <span
                key={m.key}
                data-mark={m.key}
                className={cn(
                  'price absolute -translate-x-1/2 text-[11px] leading-4 whitespace-nowrap',
                  LANE_TOP[m.lane],
                  tone(m.key, model.side),
                )}
                style={{ left: `clamp(${half}px, ${pct(m.x)}, calc(100% - ${half}px))` }}
              >
                {m.label}
              </span>
            )
          })}
        </div>
      </div>
      <div aria-hidden className="flex justify-between text-[11px] text-muted-foreground">
        <span>Loss</span>
        <span>Profit</span>
      </div>
    </div>
  )
}
