import { ChevronDown } from 'lucide-react'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { LayerList } from '@/features/chart/layers/LayerList'
import { useLayers } from '@/features/chart/layers/useLayers'
import { label } from '@/features/help/terms'

/** "Layers 6 on" in the market row: the list of layers, in a popover. */
export function LayersMenu() {
  const [open, setOpen] = useState(false)
  const { count } = useLayers()
  // The list "What is on the chart now" takes the focus itself; the button must not take it back.
  const asked = useRef(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm">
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
          if (asked.current) event.preventDefault()
          asked.current = false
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
