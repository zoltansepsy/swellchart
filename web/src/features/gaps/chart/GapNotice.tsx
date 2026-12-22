import { useEffect, useState } from 'react'

import { useGapNotice } from '@/features/gaps/notice'

const SHOWN_MS = 8000
/** The region is in the page before its text: screen readers announce changes, not what is there. */
const AFTER_MOUNT_MS = 50

/** The chart's gap status line: said once, then gone; also announced to screen readers. */
export function GapNotice() {
  const text = useGapNotice((s) => s.text)
  const set = useGapNotice((s) => s.set)
  const [shown, setShown] = useState<string | null>(null)
  useEffect(() => {
    const show = setTimeout(() => setShown(text), text === null ? 0 : AFTER_MOUNT_MS)
    const hide = text === null ? undefined : setTimeout(() => set(null), SHOWN_MS)
    return () => {
      clearTimeout(show)
      clearTimeout(hide)
    }
  }, [text, set])
  return (
    <div role="status" className="contents">
      {shown && (
        <p className="pointer-events-none absolute bottom-10 left-3 z-20 max-w-[min(28rem,80%)] rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm">
          {shown}
        </p>
      )}
    </div>
  )
}
