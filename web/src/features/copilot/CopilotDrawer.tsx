import { History, SquarePen, X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { lazy, Suspense, useRef, type KeyboardEvent, type ReactNode } from 'react'

import type { LayoutMode } from '@/app/layout'
import { ErrorState } from '@/components/ErrorState'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { RenderBoundary } from '@/features/copilot/RenderBoundary'
import { TOUCH_ICON } from '@/features/copilot/touch'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { useOpenerOrToggleOnClose, useReturnFocus } from '@/hooks/useReturnFocus'
import { useCopilot } from '@/stores/copilot'
import { reloadPage } from '@/lib/reload'
import { PANEL } from '@/lib/panels'
import { useUi } from '@/stores/ui'

// The chat and the markdown library load on first use.
const CopilotPanel = lazy(() => import('@/features/copilot/panel/CopilotPanel'))

const DESCRIPTION = "Answers come only from the app's own analysis."

/** In the main bundle, so Close works while the panel loads. */
function Header({ mode, title }: { mode: LayoutMode; title: ReactNode }) {
  const view = useCopilot((s) => s.view)
  const size = mode === 'phone' ? 'icon-lg' : 'icon-sm'
  const touch = mode === 'phone' ? 'size-11' : TOUCH_ICON
  return (
    <div
      className={
        mode === 'phone'
          ? 'flex h-[calc(3.5rem+env(safe-area-inset-top))] shrink-0 items-center gap-1 border-b pt-[env(safe-area-inset-top)] pr-2 pl-3'
          : 'flex h-10 shrink-0 items-center gap-1 border-b pr-1 pl-3'
      }
    >
      {title}
      <Button
        variant="ghost"
        size={size}
        className={touch}
        aria-label="New chat"
        onClick={() => useCopilot.getState().newChat()}
      >
        <SquarePen />
      </Button>
      <Button
        variant={view === 'list' ? 'secondary' : 'ghost'}
        size={size}
        className={touch}
        aria-label="Conversations"
        aria-pressed={view === 'list'}
        onClick={() => useCopilot.getState().setView(view === 'list' ? 'chat' : 'list')}
      >
        <History />
      </Button>
      <Button
        variant="ghost"
        size={size}
        className={touch}
        aria-label="Close copilot"
        onClick={() => useUi.getState().setCopilotOpen(false)}
      >
        <X />
      </Button>
    </div>
  )
}

function Body({ mode }: { mode: LayoutMode }) {
  return (
    // A failed load of the panel's code stays failed until the page is loaded again.
    <RenderBoundary fallback={(error) => <ErrorState compact error={error} onRetry={reloadPage} />}>
      <Suspense fallback={<ListSkeleton label="copilot" />}>
        <CopilotPanel mode={mode} />
      </Suspense>
    </RenderBoundary>
  )
}

/** Phone: a full-width sheet over the screen. */
function PhoneSurface() {
  const open = useUi((s) => s.copilotOpen)
  const setOpen = useUi((s) => s.setCopilotOpen)
  const returnFocus = useReturnFocus(open)
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent
        side="right"
        showCloseButton={false}
        tabIndex={-1}
        className="gap-0 outline-none data-[side=right]:w-full data-[side=right]:sm:max-w-none"
        // Focus the sheet, not its first field: the on-screen keyboard must not jump up.
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          ;(event.currentTarget as HTMLElement | null)?.focus()
        }}
        onCloseAutoFocus={returnFocus}
      >
        <SheetDescription className="sr-only">{DESCRIPTION}</SheetDescription>
        <Header mode="phone" title={<SheetTitle className="flex-1 text-sm">Copilot</SheetTitle>} />
        <Body mode="phone" />
      </SheetContent>
    </Sheet>
  )
}

/** Desktop and tablet: a panel on the right edge. Not modal: the chart and lists stay usable. */
function SidePanelSurface({ mode }: { mode: 'desktop' | 'tablet' }) {
  const open = useUi((s) => s.copilotOpen)
  const ref = useRef<HTMLElement>(null)
  useOpenerOrToggleOnClose(open, '[data-panel-toggle="copilot"]', ref)
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing) return
    event.stopPropagation()
    useUi.getState().setCopilotOpen(false)
  }
  return (
    <AnimatePresence>
      {open && (
        <motion.aside
          ref={ref}
          aria-label="Copilot"
          className={`absolute inset-y-0 right-0 z-40 flex flex-col border-l bg-card ${PANEL[mode === 'desktop' ? 'copilotDesktop' : 'copilotTablet'].width}`}
          initial={{ x: '100%' }}
          animate={{ x: 0 }}
          exit={{ x: '100%' }}
          transition={{ duration: 0.2, ease: 'easeOut' }}
          onKeyDown={onKeyDown}
        >
          <Header mode={mode} title={<h2 className="flex-1 text-sm font-medium">Copilot</h2>} />
          <Body mode={mode} />
        </motion.aside>
      )}
    </AnimatePresence>
  )
}

/** The copilot, on every screen (spec: AI copilot). */
export function CopilotDrawer({ mode }: { mode: LayoutMode }) {
  const announcement = useCopilot((s) => s.announcement)
  return (
    <>
      {/* Explicit aria-live, no role: Radix leaves such nodes readable under a modal sheet. */}
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {announcement}
      </div>
      {mode === 'phone' ? <PhoneSurface /> : <SidePanelSurface mode={mode} />}
    </>
  )
}
