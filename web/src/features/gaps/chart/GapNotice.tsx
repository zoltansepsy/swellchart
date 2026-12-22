import { useEffect } from 'react'

import { useGapNotice } from '@/features/gaps/notice'

const SHOWN_MS = 8000

/** The chart's gap status line: said once, then gone; also announced to screen readers. */
export function GapNotice() {
  const text = useGapNotice((s) => s.text)
  const set = useGapNotice((s) => s.set)
  useEffect(() => {
    if (text === null) return
    const timer = setTimeout(() => set(null), SHOWN_MS)
    return () => clearTimeout(timer)
  }, [text, set])
  return (
    <div role="status" className="contents">
      {text && (
        <p className="pointer-events-none absolute bottom-10 left-3 z-20 max-w-[min(28rem,80%)] rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm">
          {text}
        </p>
      )}
    </div>
  )
}
