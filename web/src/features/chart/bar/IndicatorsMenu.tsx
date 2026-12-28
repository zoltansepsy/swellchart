import { ChevronDown } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { label } from '@/features/help/terms'
import { useUi, type ChartPane } from '@/stores/ui'

const PANES: { pane: ChartPane; name: string }[] = [
  { pane: 'volume', name: label('volume') },
  { pane: 'rsi', name: 'RSI' },
  { pane: 'macd', name: label('macd') },
]

/** The panes under the chart, switched on and off. */
export function IndicatorsMenu() {
  const panes = useUi((s) => s.panes)
  const togglePane = useUi((s) => s.togglePane)
  const on = PANES.filter((p) => panes[p.pane]).map((p) =>
    p.pane === 'volume' ? p.name.toLowerCase() : p.name,
  )
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm">
          Indicators
          <span className="text-muted-foreground">{on.join(', ') || 'none'}</span>
          <ChevronDown aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" aria-label="Indicators" className="flex w-44 flex-col gap-1 p-2">
        {PANES.map(({ pane, name }) => (
          <Button
            key={pane}
            size="sm"
            variant={panes[pane] ? 'secondary' : 'ghost'}
            aria-pressed={panes[pane]}
            className="justify-between"
            onClick={() => togglePane(pane)}
          >
            {name}
            <span className="text-xs text-muted-foreground">{panes[pane] ? 'on' : 'off'}</span>
          </Button>
        ))}
      </PopoverContent>
    </Popover>
  )
}
