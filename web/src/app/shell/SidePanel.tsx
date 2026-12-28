import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useRef } from 'react'

import { MarketPanel } from '@/app/shell/MarketPanel'
import { SelectionDetails } from '@/app/shell/SelectionDetails'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useFocusToggleOnClose } from '@/hooks/useReturnFocus'
import { useUi } from '@/stores/ui'
import { PANEL } from '@/lib/panels'
import { cn } from '@/lib/utils'

/** Tablet: one collapsible panel, Watchlist or Details, sliding over the chart's right edge. */
export function SidePanel() {
  const panel = useUi((s) => s.sidePanel)
  const setPanel = useUi((s) => s.setSidePanel)
  const ref = useRef<HTMLElement>(null)
  useFocusToggleOnClose(panel !== 'closed', '[data-panel-toggle="side"]', ref)
  return (
    <AnimatePresence>
      {panel !== 'closed' && (
        <motion.aside
          ref={ref}
          aria-label="Side panel"
          className={cn(
            'absolute inset-y-0 right-0 z-30 flex flex-col border-l bg-card',
            PANEL.side.width,
          )}
          initial={{ x: '100%' }}
          animate={{ x: 0 }}
          exit={{ x: '100%' }}
          transition={{ duration: 0.2, ease: 'easeOut' }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') setPanel('closed')
          }}
        >
          <Tabs
            value={panel}
            onValueChange={(value) => setPanel(value as 'watchlist' | 'details')}
            className="min-h-0 flex-1 gap-0"
          >
            <div className="flex h-10 shrink-0 items-center justify-between border-b px-2">
              <TabsList variant="line">
                <TabsTrigger value="watchlist">Watchlist</TabsTrigger>
                <TabsTrigger value="details">Details</TabsTrigger>
              </TabsList>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Close side panel"
                onClick={() => setPanel('closed')}
              >
                <X />
              </Button>
            </div>
            <TabsContent value="watchlist" className="relative min-h-0 overflow-y-auto">
              <MarketPanel showTimeframes={false} onSelectInstrument={() => setPanel('closed')} />
            </TabsContent>
            <TabsContent value="details" className="relative min-h-0 overflow-y-auto">
              <SelectionDetails />
            </TabsContent>
          </Tabs>
        </motion.aside>
      )}
    </AnimatePresence>
  )
}
