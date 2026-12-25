import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useRef } from 'react'

import { DRAWER_TABS } from '@/app/shell/drawerTabs'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useFocusToggleOnClose } from '@/hooks/useReturnFocus'
import { cn } from '@/lib/utils'
import { useUi, type DrawerTab } from '@/stores/ui'

/**
 * Desktop: the gap ledger, the trade plans and the news, sliding up over the chart's bottom edge. Closed by
 * default; the header's "Gaps, plans and news" button opens it.
 */
export function BottomDrawer() {
  const open = useUi((s) => s.drawerOpen)
  const copilotOpen = useUi((s) => s.copilotOpen)
  const tab = useUi((s) => s.drawerTab)
  const setTab = useUi((s) => s.setDrawerTab)
  const setOpen = useUi((s) => s.setDrawerOpen)
  const ref = useRef<HTMLElement>(null)
  useFocusToggleOnClose(open, '[data-panel-toggle="drawer"]', ref)
  return (
    <AnimatePresence>
      {open && (
        <motion.section
          ref={ref}
          aria-label="Gaps, plans and news"
          // Beside the copilot, so neither covers the other.
          className={cn(
            'absolute bottom-0 left-0 z-30 flex flex-col border-t bg-card',
            copilotOpen ? 'right-112' : 'right-0',
          )}
          initial={{ y: '100%' }}
          animate={{ y: 0 }}
          exit={{ y: '100%' }}
          transition={{ duration: 0.2, ease: 'easeOut' }}
        >
          <Tabs value={tab} onValueChange={(value) => setTab(value as DrawerTab)} className="gap-0">
            <div className="flex h-10 shrink-0 items-center justify-between border-b px-2">
              <TabsList variant="line">
                {DRAWER_TABS.map(({ value, label, icon: Icon }) => (
                  <TabsTrigger key={value} value={value}>
                    <Icon aria-hidden />
                    {label}
                  </TabsTrigger>
                ))}
              </TabsList>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Close drawer"
                onClick={() => setOpen(false)}
              >
                <X />
              </Button>
            </div>
            {DRAWER_TABS.map(({ value, Component }) => (
              <TabsContent key={value} value={value} className="h-72 overflow-auto">
                <Component />
              </TabsContent>
            ))}
          </Tabs>
        </motion.section>
      )}
    </AnimatePresence>
  )
}
