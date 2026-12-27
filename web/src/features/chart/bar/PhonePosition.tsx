/** Row 6: the own position of this market, with what is at risk. */
import { sizeText } from '@/features/account/text'
import { positionFacts } from '@/features/chart/bar/position'
import type { ChartPosition } from '@/features/account/queries'
import { useChart } from '@/features/chart/overlays/hooks'
import { label } from '@/features/help/terms'
import type { MarginMode } from '@/lib/account'
import { cn } from '@/lib/utils'

export function PhonePosition({
  positions,
  marginMode,
}: {
  positions: readonly ChartPosition[]
  marginMode: MarginMode | null
}) {
  const { decimals } = useChart()
  return positions.map((p) => {
    const facts = positionFacts(p, marginMode, decimals)
    const cells = [
      [
        `${p.side === 'long' ? 'Long' : 'Short'} ${sizeText(p.qty, p.symbol)}, at risk`,
        facts.atRisk,
        false,
      ],
      [label('your-stop'), facts.stop, facts.noStop],
      [label('your-liquidation'), facts.liquidation, false],
    ] as const
    return (
      <dl
        key={`${p.symbol}:${p.position_idx}`}
        data-testid="phone-position"
        className="grid min-h-12 grid-cols-[1.3fr_1fr_1fr] items-center gap-2 border-t px-3"
      >
        {cells.map(([name, value, warn]) => (
          <div key={name} className="min-w-0">
            <dt className="text-xs text-muted-foreground">{name}</dt>
            <dd className={cn('price text-sm', warn && 'text-warning')}>{value}</dd>
          </div>
        ))}
      </dl>
    )
  })
}
