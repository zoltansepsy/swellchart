import { X } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { useIsPhone } from '@/app/layout'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Sheet, SheetClose, SheetContent, SheetTitle } from '@/components/ui/sheet'
import { RenderBoundary } from '@/features/copilot/RenderBoundary'
import { closeHelp, showHelp, useHelp } from '@/features/help/helpStore'
import { reloadPage } from '@/lib/reload'
import { useCopilot } from '@/stores/copilot'

const HelpPanel = lazy(() => import('@/features/help/HelpPanel'))

const marked = (state: unknown) => (state as { help?: boolean } | null)?.help === true

/**
 * On a phone the open panel has its own entry in the browser's history, so that the back button
 * closes the panel and does not leave the screen. A closed panel never stays on that entry: after
 * a reload or "forward" it goes back off it, so that no press of back does nothing.
 */
function useBackCloses(open: boolean) {
  const phone = useIsPhone()
  const navigate = useNavigate()
  const location = useLocation()
  const mark = marked(location.state)
  const was = useRef({ open: false, mark: false })
  useEffect(() => {
    const before = was.current
    was.current = { open, mark }
    // Nothing to do when neither changed (development runs an effect twice).
    const changed = open !== before.open || mark !== before.mark
    if (open) {
      if (!before.open && phone && !mark) {
        const { pathname, search, hash, state } = location
        void navigate({ pathname, search, hash }, { state: { ...(state as object), help: true } })
      } else if (before.mark && !mark) closeHelp()
    } else if (mark) {
      if (changed) void navigate(-1)
    } else {
      // Off the panel's entry, so that a form's "Keep editing" leaves the history as it was.
      const { then } = useHelp.getState()
      if (then) {
        useHelp.setState({ then: null })
        void navigate(then)
      }
    }
    // Only a change of these two says something; the location is read as it is then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, mark])
}

/**
 * The one help panel, opened from anywhere through its store (spec: Words and hints). The sheet is
 * here, so that it opens at once and takes the keys; what it holds loads on first use.
 */
export function HelpHost() {
  const open = useHelp((s) => s.open)
  const content = useRef<HTMLDivElement>(null)
  useBackCloses(open)

  useEffect(() => {
    useHelp.setState({ opener: showHelp })
    return () => useHelp.setState({ opener: null })
  }, [])

  const onCloseAutoFocus = (event: Event) => {
    event.preventDefault()
    const { focus, from } = useHelp.getState()
    // Asked again: the copilot's field may have been there while the panel still held the focus.
    if (focus === 'copilot') return useCopilot.getState().requestFocus()
    const target = focus === 'back' && from?.isConnected ? from : document.getElementById('main')
    target?.focus()
  }

  return (
    <Sheet open={open} onOpenChange={(next) => !next && closeHelp()}>
      <SheetContent
        ref={content}
        side="right"
        showCloseButton={false}
        tabIndex={-1}
        aria-describedby={undefined}
        data-help-panel
        className="gap-0 pt-[env(safe-area-inset-top)] outline-none data-[side=right]:w-full"
        // The sheet, not its first button: the panel then moves to where it belongs.
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          content.current?.focus()
        }}
        onCloseAutoFocus={onCloseAutoFocus}
      >
        <div className="flex shrink-0 items-center gap-2 border-b py-1 pr-2 pl-4">
          <SheetTitle className="flex-1">Help</SheetTitle>
          <SheetClose asChild>
            <Button variant="ghost" size="icon-lg" className="size-10" aria-label="Close">
              <X />
            </Button>
          </SheetClose>
        </div>
        {/* A failed load of the panel's code stays failed until the page is loaded again. */}
        <RenderBoundary
          fallback={(error) => (
            <ErrorState compact title="Help did not load" error={error} onRetry={reloadPage} />
          )}
        >
          <Suspense
            fallback={
              <p role="status" className="p-4 text-sm">
                Loading…
              </p>
            }
          >
            <HelpPanel />
          </Suspense>
        </RenderBoundary>
      </SheetContent>
    </Sheet>
  )
}
