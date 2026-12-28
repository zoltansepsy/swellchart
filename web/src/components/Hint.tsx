import { CircleHelp } from 'lucide-react'
import { Popover as PopoverPrimitive } from 'radix-ui'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

import { useIsPhone } from '@/app/layout'
import { BottomSheet } from '@/components/BottomSheet'
import { useOpenHint } from '@/components/openHint'
import { Said } from '@/components/Said'
import { Popover, PopoverContent } from '@/components/ui/popover'
import { useHelp } from '@/features/help/helpStore'
import { loadTermTexts, useTermText } from '@/features/help/loadTermTexts'
import { spoken } from '@/features/help/spoken'
import { label, type TermKey } from '@/features/help/terms'
import { cn } from '@/lib/utils'

export const OPEN_DELAY = 300
export const CLOSE_DELAY = 150

/** `hover` closes when the pointer leaves; `pinned` (a click or tap) and `keyboard` stay. */
type Mode = 'closed' | 'hover' | 'pinned' | 'keyboard'

interface HintProps {
  term: TermKey
  /** The value now, with its label: the third part of the card. */
  live?: ReactNode
  /** The label as shown, when it is not the term's own ("Invalid below"). */
  children?: ReactNode
  /** The card's name, when `children` is not plain text. */
  name?: string
  /** Only the ?, for a label that stands elsewhere (a fold's title, a column head with a button). */
  bare?: boolean
  /**
   * For a label that may wrap: the ? stands behind its last word, not beside the block of text.
   * Whatever holds the hint must be `relative`, so that the ? scrolls with it.
   */
  flow?: boolean
  className?: string
}

/**
 * A label with a small ? that explains it (spec: Words and hints). A hint is an extra: never the
 * only name of a number, and never the only place of a warning or of a button. Its touch area
 * reaches 15 px past the icon: a pane that holds hints needs a padding of 16 px or more, or the
 * area is cut off at its edge.
 */
export function Hint({ term, live, children, name, bare, flow, className }: HintProps) {
  const title = name ?? (typeof children === 'string' ? children : label(term))
  const phone = useIsPhone()
  const [mode, setMode] = useState<Mode>('closed')
  const open = mode !== 'closed'
  // The card and the sheet are built once a hint has been opened: a screen holds hundreds.
  const [used, setUsed] = useState(false)
  if (open && !used) setUsed(true)
  const wrap = useRef<HTMLSpanElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const card = useRef<HTMLDivElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const id = useId()

  const stop = () => window.clearTimeout(timer.current)
  useEffect(() => stop, [])
  const close = () => {
    stop()
    setMode('closed')
  }

  // One card at a time: another hint that opens, by hover too, closes this one, pinned or not.
  useEffect(() => {
    if (!open) return
    useOpenHint.setState({ id })
    return useOpenHint.subscribe((s) => {
      if (s.id !== id) setMode('closed')
    })
  }, [open, id])

  // Focus alone never opens a card: tabbing along would flash one after the other.
  const enter = (event: React.PointerEvent) => {
    if (phone || event.pointerType !== 'mouse') return
    stop()
    // A button held down is a drag or a pan passing over, not a question.
    if (open || event.buttons !== 0) return
    loadTermTexts().catch(() => {})
    timer.current = window.setTimeout(() => setMode('hover'), OPEN_DELAY)
  }
  const leave = (event: React.PointerEvent) => {
    if (event.pointerType !== 'mouse') return
    stop()
    if (mode === 'hover') timer.current = window.setTimeout(() => setMode('closed'), CLOSE_DELAY)
  }

  /** The card's link, or the card itself while there is none. */
  const focusCard = () => {
    const el = card.current
    ;(el?.querySelector<HTMLElement>('button') ?? el)?.focus()
  }
  const click = (event: React.MouseEvent) => {
    // Asking about a label is not pressing the row that holds it.
    event.stopPropagation()
    stop()
    // Enter and Space (and a screen reader) give a click without a pointer.
    const byKey = event.detail === 0
    if (mode === 'keyboard' || mode === 'pinned') return close()
    setMode(byKey ? 'keyboard' : 'pinned')
    if (byKey && mode === 'hover') focusCard()
  }

  const body = <HintBody term={term} open={open} live={live} onLeave={close} from={button} />

  return (
    <span
      ref={wrap}
      className={cn(!flow && 'inline-flex items-center gap-1', className)}
      onPointerEnter={enter}
      onPointerLeave={leave}
      onPointerDown={stop}
    >
      {!bare && (
        // In running text the room for the ? is the label's own padding, so that no line can break
        // between the last word and it.
        <span className={flow ? 'pr-[18px]' : undefined}>
          <Said>{children ?? label(term)}</Said>
        </span>
      )}
      {/* The hit area is larger than the icon: 26 px, and 44 px under a finger. */}
      <button
        ref={button}
        type="button"
        data-hint={term}
        aria-label={`What is ${spoken(title)}?`}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={click}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') event.stopPropagation()
        }}
        className={cn(
          // Without a place of its own it stands where the text ends.
          flow ? 'absolute mt-px -ml-3.5' : 'relative',
          'inline-flex size-3.5 shrink-0 cursor-help items-center justify-center rounded-full text-muted-foreground outline-none before:absolute before:-inset-1.5 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 aria-expanded:text-foreground pointer-coarse:before:-inset-[15px]',
        )}
      >
        <CircleHelp aria-hidden className="size-3.5" />
      </button>
      {used && !phone && (
        <Popover open={open} onOpenChange={(next) => !next && close()}>
          <PopoverPrimitive.Anchor virtualRef={button as React.RefObject<HTMLButtonElement>} />
          <PopoverContent
            ref={card}
            id={id}
            tabIndex={-1}
            aria-label={title}
            // Above, so that it leaves the value under the label in sight.
            side="top"
            hideWhenDetached
            sideOffset={4}
            collisionPadding={8}
            // Fades only, so nothing moves for anyone.
            className="w-[300px] max-w-[calc(100vw-1rem)] gap-2 border p-3 ring-0 data-open:zoom-in-100 data-closed:zoom-out-100 data-[side=bottom]:slide-in-from-top-0 data-[side=left]:slide-in-from-right-0 data-[side=right]:slide-in-from-left-0 data-[side=top]:slide-in-from-bottom-0"
            onPointerEnter={enter}
            onPointerLeave={leave}
            onOpenAutoFocus={(event) => {
              event.preventDefault()
              if (mode === 'keyboard') focusCard()
            }}
            onCloseAutoFocus={(event) => event.preventDefault()}
            onEscapeKeyDown={() => {
              if (card.current?.contains(document.activeElement)) button.current?.focus()
            }}
            onInteractOutside={(event) => {
              // The ? handles its own clicks.
              if (wrap.current?.contains(event.target as Node)) event.preventDefault()
            }}
            onKeyDown={(event) => {
              // The card stands at the end of the page: Tab goes on from the ?, not from there.
              if (event.key !== 'Tab') return
              if (event.shiftKey) event.preventDefault()
              button.current?.focus()
              close()
            }}
            // React hands events of the portal to the wrapper too; a press in the card stays there.
            onPointerDown={(event) => event.stopPropagation()}
            onClick={(event) => event.stopPropagation()}
          >
            <p className="text-sm font-medium">
              <Said>{title}</Said>
            </p>
            {body}
            <PopoverPrimitive.Arrow className="fill-popover drop-shadow-[0_1px_0_var(--muted-foreground)]" />
          </PopoverContent>
        </Popover>
      )}
      {used && phone && (
        // React hands the sheet's clicks (×, the dimmed page) up to whatever holds the hint.
        <span className="contents" onClick={(event) => event.stopPropagation()}>
          <BottomSheet
            open={open}
            onOpenChange={(next) => !next && close()}
            title={spoken(title)}
            snapPoints={[0.45]}
          >
            <div id={id} className="flex flex-col gap-2 px-4 pt-2 pb-4">
              {body}
            </div>
          </BottomSheet>
        </span>
      )}
    </span>
  )
}

/** The hint, the value now and the way to the help panel: the same in the card and the sheet. */
function HintBody({
  term,
  open,
  live,
  onLeave,
  from,
}: {
  term: TermKey
  open: boolean
  live: ReactNode
  onLeave: () => void
  /** The ?, which gets the focus back from the help panel. */
  from: React.RefObject<HTMLButtonElement | null>
}) {
  const { text, failed } = useTermText(term, open)
  const opener = useHelp((s) => s.opener)
  return (
    <>
      <p className="text-sm">
        {text?.hint ??
          (failed ? 'The explanation could not be loaded. Close this and try again.' : 'Loading…')}
      </p>
      {live && (
        <p className="text-xs text-muted-foreground">
          <Said>{live}</Said>
        </p>
      )}
      {opener && (
        <button
          type="button"
          className="self-start rounded-sm text-xs text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          onClick={() => {
            onLeave()
            opener(term, from.current)
          }}
        >
          More in Help →
        </button>
      )}
    </>
  )
}
