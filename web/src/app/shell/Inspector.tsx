import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useRef } from 'react'

import { DETAIL_VIEWS } from '@/app/shell/detailViews'
import { SelectionDetails } from '@/app/shell/SelectionDetails'
import { Button } from '@/components/ui/button'
import { useFocusToggleOnClose } from '@/hooks/useReturnFocus'
import { useUi } from '@/stores/ui'
import { PANEL } from '@/lib/panels'
import { cn } from '@/lib/utils'

/**
 * Desktop: the selected scenario, plan or gap, sliding over the right edge (spec: Design
 * principles, 1). The chart screen draws itself narrower beside it (`useCoveredRight`).
 */
export function Inspector() {
  const open = useUi((s) => s.inspectorOpen)
  const selection = useUi((s) => s.selection)
  const setOpen = useUi((s) => s.setInspectorOpen)
  const clear = useUi((s) => s.clearSelection)
  const ref = useRef<HTMLElement>(null)
  useFocusToggleOnClose(open, '[data-panel-toggle="inspector"]', ref)
  return (
    <AnimatePresence>
      {open && (
        <motion.aside
          ref={ref}
          aria-label="Details"
          className={cn(
            'absolute inset-y-0 right-0 z-30 flex flex-col border-l bg-card',
            PANEL.side.width,
          )}
          initial={{ x: '100%' }}
          animate={{ x: 0 }}
          exit={{ x: '100%' }}
          transition={{ duration: 0.2, ease: 'easeOut' }}
        >
          <div className="flex h-10 shrink-0 items-center gap-1 border-b pr-1 pl-3">
            <h2 className="flex-1 text-sm font-medium">
              {selection ? DETAIL_VIEWS[selection.kind].title : 'Details'}
            </h2>
            {selection && (
              <Button variant="ghost" size="xs" onClick={clear}>
                Clear selection
              </Button>
            )}
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Close details"
              onClick={() => setOpen(false)}
            >
              <X />
            </Button>
          </div>
          <div className="relative min-h-0 flex-1 overflow-y-auto">
            <SelectionDetails />
          </div>
        </motion.aside>
      )}
    </AnimatePresence>
  )
}
