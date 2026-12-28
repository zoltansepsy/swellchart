import { useEffect, useState } from 'react'

/** A grid chart narrower or lower than this gets the short head: its candles need the room. */
export const SMALL_CELL = { width: 600, height: 280 }

/** Whether this cell is small. Its size does not follow its head, so this cannot loop. */
export function useSmallCell(cell: HTMLElement | null): boolean {
  const [small, setSmall] = useState(false)
  useEffect(() => {
    if (!cell) return
    const observer = new ResizeObserver(() => {
      const { clientWidth: w, clientHeight: h } = cell
      setSmall(w > 0 && (w < SMALL_CELL.width || h < SMALL_CELL.height))
    })
    observer.observe(cell)
    return () => observer.disconnect()
  }, [cell])
  return small
}
