import { animate, motion, useDragControls, useMotionValue, useReducedMotion } from 'motion/react'
import { X } from 'lucide-react'
import { Dialog } from 'radix-ui'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { resolveSnap, snapOffsets } from '@/components/bottomSheetSnap'
import { useReturnFocus } from '@/hooks/useReturnFocus'

const SPRING = { type: 'spring', stiffness: 420, damping: 42 } as const

interface BottomSheetProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  /** Heights as fractions of the viewport, ascending. */
  snapPoints?: readonly number[]
  /** Index into snapPoints the sheet opens at. */
  initialSnap?: number
  children: ReactNode
}

/**
 * A sheet that slides over the content from the bottom and can be dragged between snap points or
 * dismissed (spec: Layout, phone). The handle is also a button, so it works from the keyboard.
 */
export function BottomSheet({ open, onOpenChange, ...rest }: BottomSheetProps) {
  const returnFocus = useReturnFocus(open)
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-background/60" />
        <Sheet onOpenChange={onOpenChange} onCloseAutoFocus={returnFocus} {...rest} />
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function Sheet({
  onOpenChange,
  onCloseAutoFocus,
  title,
  description,
  snapPoints = [0.5, 0.92],
  initialSnap = 0,
  children,
}: Omit<BottomSheetProps, 'open'> & { onCloseAutoFocus: (event: Event) => void }) {
  const reduced = useReducedMotion()
  const controls = useDragControls()
  const viewport = typeof window === 'undefined' ? 800 : window.innerHeight
  const offsets = snapOffsets(snapPoints, viewport)
  const tallest = snapPoints[snapPoints.length - 1]!
  const [snap, setSnap] = useState(Math.min(initialSnap, snapPoints.length - 1))
  const y = useMotionValue(tallest * viewport)
  const sheet = useRef<HTMLDivElement>(null)

  const settle = (index: number) => {
    setSnap(index)
    void animate(y, offsets[index]!, reduced ? { duration: 0 } : SPRING)
  }

  // Slide up from below the screen when the sheet appears; later moves go through settle().
  const entry = useRef({ target: offsets[snap]!, reduced })
  useEffect(() => {
    const { target, reduced: skip } = entry.current
    const running = animate(y, target, skip ? { duration: 0 } : SPRING)
    return () => running.stop()
  }, [y])

  const multi = snapPoints.length > 1
  const atTop = snap === snapPoints.length - 1
  const handle = <span className="h-1 w-10 rounded-full bg-muted-foreground/40" />

  return (
    <Dialog.Content
      asChild
      {...(description ? {} : { 'aria-describedby': undefined })}
      onCloseAutoFocus={onCloseAutoFocus}
      // Escape in an inline form (`data-inline-form`) closes the form, not the sheet, and while a
      // request runs (`data-busy`) it does nothing, or the answer would have nowhere to show. Radix
      // hears it on the document before the form does, so the form cannot stop it.
      onEscapeKeyDown={(event) => {
        const inForm =
          event.target instanceof Element && event.target.closest('[data-inline-form]') !== null
        if (inForm || sheet.current?.querySelector('[data-busy]')) event.preventDefault()
      }}
      onOpenAutoFocus={(event) => {
        // Focus the sheet, not its handle button, so no focus ring shows on open.
        event.preventDefault()
        sheet.current?.focus()
      }}
    >
      <motion.div
        ref={sheet}
        data-bottom-sheet
        data-snap={snap}
        style={{ y, height: `${tallest * 100}dvh` }}
        drag="y"
        dragControls={controls}
        dragListener={false}
        dragConstraints={{ top: 0 }}
        dragElastic={0.1}
        dragMomentum={false}
        onDragEnd={(_event, info) => {
          const result = resolveSnap({
            snaps: snapPoints,
            viewport,
            y: y.get(),
            velocity: info.velocity.y,
          })
          if (result === 'close') onOpenChange(false)
          else settle(result)
        }}
        className="fixed inset-x-0 bottom-0 z-50 flex flex-col rounded-t-lg border-t bg-popover text-popover-foreground outline-none"
      >
        {multi ? (
          <button
            type="button"
            aria-label={atTop ? 'Collapse sheet' : 'Expand sheet'}
            onPointerDown={(event) => controls.start(event)}
            onClick={() => settle(atTop ? 0 : snap + 1)}
            className="flex shrink-0 touch-none items-center justify-center py-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {handle}
          </button>
        ) : (
          <div
            aria-hidden
            onPointerDown={(event) => controls.start(event)}
            className="flex shrink-0 touch-none items-center justify-center py-3"
          >
            {handle}
          </div>
        )}
        <div className="flex shrink-0 items-center justify-between gap-2 pr-2 pl-4">
          <Dialog.Title className="text-base font-medium">{title}</Dialog.Title>
          <Dialog.Close
            aria-label="Close"
            className="flex size-8 items-center justify-center rounded-lg text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <X className="size-4" aria-hidden />
          </Dialog.Close>
        </div>
        {description && <Dialog.Description className="sr-only">{description}</Dialog.Description>}
        {/* The part of the sheet below the screen takes no room, so the end of the body can scroll into view. */}
        <div
          className="min-h-0 flex-1 overflow-y-auto pb-[env(safe-area-inset-bottom)]"
          style={{ marginBottom: offsets[snap] }}
        >
          {children}
        </div>
      </motion.div>
    </Dialog.Content>
  )
}
