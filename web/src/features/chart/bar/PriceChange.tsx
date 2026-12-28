/** How far the newest candle has moved, with what it is over: "↑ 0.20% today". */
import { changeWords } from '@/features/help/terms'
import { formatPct } from '@/lib/format'

export function PriceChange({
  pct,
  timeframe,
  replay,
}: {
  pct: number
  timeframe: string
  replay: boolean
}) {
  return (
    <>
      <span className="price">
        {`${pct > 0 ? '↑ ' : pct < 0 ? '↓ ' : ''}${formatPct(pct).replace(/^[+−]/, '')}`}
      </span>{' '}
      {changeWords(timeframe, replay)}
    </>
  )
}
