import { Button } from '@/components/ui/button'
import type { WaveSupport } from '@/features/scenarios/waveSupport'
import { useUi } from '@/stores/ui'

/**
 * "Wave counts run on BTCUSDT · Binance spot", each with a link that switches to it. For a market
 * of another coin it says first that the counts are Bitcoin's only.
 */
export function WaveInstrumentsNote({
  runsOn,
  bitcoinOnly = false,
}: {
  runsOn: WaveSupport['runsOn']
  bitcoinOnly?: boolean
}) {
  const setInstrument = useUi((s) => s.setInstrument)
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1">
      {bitcoinOnly ? 'Wave counts are for Bitcoin only.' : 'Wave counts run on'}
      {bitcoinOnly && runsOn.length > 0 && ' Open'}
      {runsOn.map((r) => (
        <Button
          key={r.key}
          variant="link"
          size="xs"
          className="h-auto p-0 text-xs"
          onClick={() => setInstrument(r.key)}
        >
          {r.name}
        </Button>
      ))}
    </span>
  )
}
