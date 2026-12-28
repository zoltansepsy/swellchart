import { Search } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'

import { ErrorState } from '@/components/ErrorState'
import { PALETTE_PLACEHOLDER } from '@/components/palettePlaceholder'
import { CommandDialog } from '@/components/ui/command-dialog'
import { RenderBoundary } from '@/features/copilot/RenderBoundary'
import { showHelp } from '@/features/help/helpStore'
import type { TermKey } from '@/features/help/terms'
import { useReturnFocus } from '@/hooks/useReturnFocus'
import { reloadPage } from '@/lib/reload'
import { useUi } from '@/stores/ui'

const CommandPalette = lazy(() => import('@/components/CommandPalette'))

interface SearchProps {
  search: string
  onSearch: (search: string) => void
}

/** Holds the focus and takes the typing until the palette is there. */
function Loading({ search, onSearch }: SearchProps) {
  return (
    <div className="p-1">
      <div className="p-1 pb-0">
        <div className="flex h-8 items-center gap-2 rounded-lg border border-input/30 bg-input/30 px-2">
          <Search aria-hidden className="size-4 shrink-0 opacity-50" />
          <input
            autoFocus
            aria-label="Search"
            placeholder={PALETTE_PLACEHOLDER}
            value={search}
            onChange={(event) => onSearch(event.target.value)}
            className="w-full bg-transparent text-sm outline-hidden"
          />
        </div>
      </div>
      <p role="status" className="py-6 text-center text-sm">
        Loading…
      </p>
    </div>
  )
}

/**
 * Ctrl or ⌘ + K (spec: Interaction), and the one palette, opened from anywhere through the store.
 * The dialog is here, so that it opens at once and takes the keys; its list loads on first use.
 */
export function CommandPaletteHost() {
  const open = useUi((s) => s.paletteOpen)
  const setOpen = useUi((s) => s.setPaletteOpen)
  const returnFocus = useReturnFocus(open)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() === 'k' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        useUi.getState().setPaletteOpen(!useUi.getState().paletteOpen)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // Each opening starts with an empty search.
  const [search, setSearch] = useState('')
  const [wasOpen, setWasOpen] = useState(open)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) setSearch('')
  }

  /** The copilot's field takes focus then: the palette must not pull it back. */
  const asked = useRef(false)
  /** A word chosen for the help panel, which opens once the palette is gone. */
  const help = useRef<{ term: TermKey | null }>(null)
  const onCloseAutoFocus = (event: Event) => {
    const wanted = help.current
    help.current = null
    if (wanted) {
      // The focus goes back first, so that the panel can give it back there.
      returnFocus(event)
      return showHelp(wanted.term)
    }
    if (!asked.current) return returnFocus(event)
    asked.current = false
    event.preventDefault()
  }

  return (
    <CommandDialog open={open} onOpenChange={setOpen} onCloseAutoFocus={onCloseAutoFocus}>
      {/* A failed load of the palette's code stays failed until the page is loaded again. */}
      <RenderBoundary
        fallback={(error) => (
          <ErrorState
            compact
            title="The command palette did not load"
            error={error}
            onRetry={reloadPage}
          />
        )}
      >
        <Suspense fallback={<Loading search={search} onSearch={setSearch} />}>
          <CommandPalette
            search={search}
            onSearch={setSearch}
            onAsk={() => (asked.current = true)}
            onHelp={(term) => (help.current = { term })}
          />
        </Suspense>
      </RenderBoundary>
    </CommandDialog>
  )
}
