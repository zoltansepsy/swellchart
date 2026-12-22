import { useEffect, useState } from 'react'

/**
 * The room the shell's stale-data banner takes at the top of the screen (its height plus a gap),
 * so the chart's readout sits below it instead of under it. 0 when there is no banner, and in
 * stories, which have no shell.
 */
export function useBannerInset(): number {
  const [inset, setInset] = useState(0)
  useEffect(() => {
    const slot = document.getElementById('stale-banner-slot')
    if (!slot) return
    const measure = () => {
      const height = slot.getBoundingClientRect().height
      setInset(height > 0 ? Math.ceil(height) + 8 : 0)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(slot)
    return () => observer.disconnect()
  }, [])
  return inset
}
