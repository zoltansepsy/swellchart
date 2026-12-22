import { Button } from '@/components/ui/button'
import type { WaveSupport } from '@/features/scenarios/waveSupport'
import { useUi } from '@/stores/ui'

/** "Wave counts run on BTCUSDT · Binance spot", each with a link that switches to it. */
export function WaveInstrumentsNote({ runsOn }: { runsOn: WaveSupport['runsOn'] }) {
  const setInstrument = useUi((s) => s.setInstrument)
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1">
      Wave counts run on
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
