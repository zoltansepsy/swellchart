import { CircleHelp } from 'lucide-react'
import { Popover as PopoverPrimitive } from 'radix-ui'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

import { useLayout } from '@/app/layout'
import { BottomSheet } from '@/components/BottomSheet'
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
  className?: string
}

/**
 * A label with a small ? that explains it (spec: Words and hints). A hint is an extra: never the
 * only name of a number, and never the only place of a warning or of a button.
 */
export function Hint({ term, live, children, name, bare, className }: HintProps) {
  const title = name ?? (typeof children === 'string' ? children : label(term))
  const phone = useLayout().mode === 'phone'
  const [mode, setMode] = useState<Mode>('closed')
  const open = mode !== 'closed'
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
    stop()
    // Enter and Space (and a screen reader) give a click without a pointer.
    const byKey = event.detail === 0
    if (mode === 'keyboard' || mode === 'pinned') return close()
    setMode(byKey ? 'keyboard' : 'pinned')
    if (byKey && mode === 'hover') focusCard()
  }

  const body = <HintBody term={term} open={open} live={live} onLeave={close} />

  return (
    <span
      ref={wrap}
      className={cn('inline-flex items-center gap-1', className)}
      onPointerEnter={enter}
      onPointerLeave={leave}
      onPointerDown={stop}
    >
      {!bare && (
        <span>
          <Said>{children ?? label(term)}</Said>
        </span>
      )}
      <Popover open={open && !phone} onOpenChange={(next) => !next && close()}>
        <PopoverPrimitive.Anchor asChild>
          {/* The hit area is larger than the icon: 26 px, and 44 px under a finger. */}
          <button
            ref={button}
            type="button"
            aria-label={`What is ${spoken(title)}?`}
            aria-haspopup="dialog"
            aria-expanded={open}
            aria-controls={open ? id : undefined}
            onClick={click}
            className="relative inline-flex size-3.5 shrink-0 cursor-help items-center justify-center rounded-full text-muted-foreground outline-none before:absolute before:-inset-1.5 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 aria-expanded:text-foreground pointer-coarse:before:-inset-[15px]"
          >
            <CircleHelp aria-hidden className="size-3.5" />
          </button>
        </PopoverPrimitive.Anchor>
        {!phone && (
          <PopoverContent
            ref={card}
            id={id}
            tabIndex={-1}
            aria-label={title}
            side="bottom"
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
        )}
      </Popover>
      {phone && (
        <BottomSheet
          open={open}
          onOpenChange={(next) => !next && close()}
          title={spoken(title)}
          snapPoints={[0.45]}
        >
          {/* A press in the sheet is not one on whatever holds the hint. */}
          <div
            id={id}
            className="flex flex-col gap-2 px-4 pt-2 pb-4"
            onClick={(event) => event.stopPropagation()}
          >
            {body}
          </div>
        </BottomSheet>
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
}: {
  term: TermKey
  open: boolean
  live: ReactNode
  onLeave: () => void
}) {
  const { text, failed } = useTermText(term, open)
  const opener = useHelp((s) => s.opener)
  return (
    <>
      <p className="text-sm">
        {text?.hint ?? (failed ? 'The explanation could not be loaded.' : 'Loading…')}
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
            opener(term)
          }}
        >
          More in Help →
        </button>
      )}
    </>
  )
}
