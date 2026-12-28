import { ChevronDown } from 'lucide-react'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { LayerList } from '@/features/chart/layers/LayerList'
import { useLayers } from '@/features/chart/layers/useLayers'
import { label } from '@/features/help/terms'
import { useChartList } from '@/stores/chartList'

/** "Layers 6 on" in the market row: the list of layers, in a popover. */
export function LayersMenu() {
  const [open, setOpen] = useState(false)
  const { count } = useLayers()
  // "What is on the chart now" gives the focus back to where it was opened from: the menu closes
  // first, this button takes the focus, and the list is asked for then.
  const asked = useRef(false)
  const button = useRef<HTMLButtonElement>(null)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button ref={button} variant="outline" size="sm">
          {label('layers')} <span className="text-muted-foreground">{count} on</span>
          <ChevronDown aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        collisionPadding={8}
        aria-label={label('layers')}
        className="max-h-(--radix-popover-content-available-height) w-80 gap-1 overflow-y-auto p-2"
        onCloseAutoFocus={(event) => {
          if (!asked.current) return
          asked.current = false
          event.preventDefault()
          button.current?.focus()
          useChartList.getState().ask()
        }}
      >
        <LayerList
          onAsk={() => {
            asked.current = true
            setOpen(false)
          }}
        />
      </PopoverContent>
    </Popover>
  )
}
