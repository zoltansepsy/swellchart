import { useId } from 'react'

import { PivotPicker } from '@/app/shell/PivotPicker'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { LayerSample } from '@/features/chart/layers/LayerSample'
import { useLayers, type Layer } from '@/features/chart/layers/useLayers'
import { useTermText } from '@/features/help/loadTermTexts'
import { useChartList } from '@/stores/chartList'

/** One layer: what it looks like, its name, what it is, and its switch. The whole row presses. */
function LayerRow({ layer }: { layer: Layer }) {
  const id = useId()
  const hint = useTermText(layer.term, true).text?.hint
  return (
    <label className="grid min-h-10 cursor-pointer grid-cols-[1.75rem_1fr_auto] items-center gap-x-2 rounded-md px-1 py-1 hover:bg-muted">
      <LayerSample term={layer.term} />
      <span className="min-w-0">
        <span className="flex items-baseline gap-2">
          <span id={`${id}-name`} className="text-sm">
            {layer.name}
          </span>
          {layer.key && (
            <kbd aria-hidden className="price text-xs text-muted-foreground">
              {layer.key}
            </kbd>
          )}
        </span>
        <span id={`${id}-hint`} className="block text-xs text-muted-foreground">
          {hint}
        </span>
      </span>
      <Switch
        checked={layer.on}
        onCheckedChange={layer.toggle}
        aria-labelledby={`${id}-name`}
        aria-describedby={`${id}-hint`}
        aria-keyshortcuts={layer.key}
      />
    </label>
  )
}

/** Why the switches do not all act on the chart on screen. */
const NOTES = {
  grid: 'The four charts draw only the wave counts, on the log scale if chosen. The other switches count for the single live chart.',
  replay:
    'Replay draws only the wave counts, on the log scale if chosen. The other switches count for the live chart.',
} as const

/**
 * Everything that can be drawn on the chart, each with its switch: the Layers menu of the desktop
 * and tablet chart, and the same list in a phone's Market sheet. `onAsk` takes over the press on
 * "What is on the chart now".
 */
export function LayerList({ onAsk }: { onAsk?: () => void }) {
  const { layers, logScale, bitcoin, mode } = useLayers()
  const askForList = useChartList((s) => s.ask)
  return (
    <div className="flex flex-col gap-1">
      {mode !== 'live' && <p className="px-1 text-xs text-muted-foreground">{NOTES[mode]}</p>}
      <div role="group" aria-label="Layers" className="flex flex-col">
        {layers.map((layer) => (
          <LayerRow key={layer.term} layer={layer} />
        ))}
      </div>
      {!bitcoin && (
        <p className="px-1 text-xs text-muted-foreground">
          Wave counts, fair value gaps, the trend filter and sudden moves are for Bitcoin only.
        </p>
      )}
      <PivotPicker />
      <LayerRow layer={logScale} />
      <Button
        size="sm"
        variant="outline"
        onClick={() => {
          if (onAsk) onAsk()
          else askForList()
        }}
      >
        What is on the chart now
      </Button>
    </div>
  )
}
