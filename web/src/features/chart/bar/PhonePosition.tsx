/** Row 6: the own position of this market, with what is at risk. */
import { ageText, sizeText } from '@/features/account/text'
import type { ChartPosition } from '@/features/account/queries'
import { useServerNow } from '@/features/account/useServerNow'
import { positionFacts, riskOld, type Risk } from '@/features/chart/bar/position'
import { useChart } from '@/features/chart/overlays/hooks'
import { label } from '@/features/help/terms'
import type { MarginMode } from '@/lib/account'
import { cn } from '@/lib/utils'

export function PhonePosition({
  positions,
  risk,
  riskFailed,
  marginMode,
  readAt,
}: {
  positions: readonly ChartPosition[]
  risk: (p: ChartPosition) => Risk
  /** The figures could not be read again. */
  riskFailed: boolean
  marginMode: MarginMode | null
  /** When they were read, if that is long ago. */
  readAt: string | null
}) {
  const { decimals } = useChart()
  const now = useServerNow()
  return (
    <>
      {positions.map((p) => {
        const found = risk(p)
        const facts = positionFacts(p, found, marginMode, decimals)
        const stale = readAt !== null || riskOld(p, found, riskFailed)
        const age = readAt ? `, read ${ageText(readAt, now)}` : stale ? ', old figure' : ''
        const cells = [
          [
            `${p.side === 'long' ? 'Long' : 'Short'} ${sizeText(p.qty, p.symbol)}, at risk${age}`,
            facts.atRisk,
            false,
          ],
          [facts.stopName, facts.stop, facts.noStop],
          [label('your-liquidation'), facts.liquidation, false],
        ] as const
        return (
          <dl
            key={`${p.symbol}:${p.position_idx}`}
            data-testid="phone-position"
            className="grid min-h-12 grid-cols-[1.3fr_1fr_1fr] items-center gap-2 border-t px-3"
          >
            {cells.map(([name, value, warn], i) => (
              <div key={i} className="min-w-0">
                <dt
                  className={cn(
                    'text-xs text-muted-foreground',
                    stale && i === 0 && 'text-warning',
                  )}
                >
                  {name}
                </dt>
                <dd className={cn('price text-sm', warn && 'text-warning')}>{value}</dd>
              </div>
            ))}
          </dl>
        )
      })}
    </>
  )
}
