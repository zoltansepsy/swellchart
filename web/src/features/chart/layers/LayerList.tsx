import { useId } from 'react'

import { PivotPicker } from '@/app/shell/PivotPicker'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import { useLayers, type Layer } from '@/features/chart/layers/useLayers'
import { useTermText } from '@/features/help/loadTermTexts'
import { useChartList } from '@/stores/chartList'

/** One layer: what it looks like, its name, what it is, and its switch. The whole row presses. */
function LayerRow({ layer }: { layer: Layer }) {
  const id = useId()
  const hint = useTermText(layer.term, true).text?.hint
  return (
    <label className="grid min-h-10 cursor-pointer grid-cols-[1.75rem_1fr_auto] items-center gap-x-2 rounded-md px-1 py-1 hover:bg-muted">
      <span aria-hidden className="grid h-4 w-7">
        {layer.sample && <span className={layer.sample} />}
      </span>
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

/**
 * Everything that can be drawn on the chart, each with its switch: the Layers menu of the desktop
 * and tablet chart, and the same list in a phone's Market sheet. `onAsk` runs after the press on
 * "What is on the chart now".
 */
export function LayerList({ onAsk }: { onAsk?: () => void }) {
  const { layers, logScale, bitcoin } = useLayers()
  const askForList = useChartList((s) => s.ask)
  return (
    <div className="flex flex-col gap-1">
      <div role="group" aria-label="Layers" className="flex flex-col">
        {layers.map((layer) => (
          <LayerRow key={layer.term} layer={layer} />
        ))}
      </div>
      {!bitcoin && (
        <p className="px-1 text-xs text-muted-foreground">
          Wave counts, fair value gaps and the trend filter are for Bitcoin only.
        </p>
      )}
      <PivotPicker />
      <LayerRow layer={logScale} />
      <Button
        size="sm"
        variant="outline"
        onClick={() => {
          askForList()
          onAsk?.()
        }}
      >
        What is on the chart now
      </Button>
    </div>
  )
}
