/** Flicks faster than this (px/s) move to the next snap point or close the sheet. */
export const FLICK_VELOCITY = 500

/** Offset of each snap point from the sheet's tallest position, in px. */
export function snapOffsets(snaps: readonly number[], viewport: number): number[] {
  const tallest = snaps[snaps.length - 1]!
  return snaps.map((snap) => (tallest - snap) * viewport)
}

/**
 * Where a released drag settles: the index of a snap point, or 'close'. `y` is the sheet's offset
 * from its tallest position (down is positive); `velocity` is in px/s (down is positive).
 * `snaps` are fractions of the viewport height, ascending.
 */
export function resolveSnap(input: {
  snaps: readonly number[]
  viewport: number
  y: number
  velocity: number
}): number | 'close' {
  const { snaps, viewport, y, velocity } = input
  const offsets = snapOffsets(snaps, viewport)
  const last = snaps.length - 1
  let nearest = 0
  offsets.forEach((offset, i) => {
    if (Math.abs(offset - y) < Math.abs(offsets[nearest]! - y)) nearest = i
  })
  const closeAt = offsets[0]! + 0.25 * snaps[0]! * viewport
  if (y > closeAt || (velocity > FLICK_VELOCITY && nearest === 0)) return 'close'
  if (velocity < -FLICK_VELOCITY) return Math.min(nearest + 1, last)
  if (velocity > FLICK_VELOCITY) return nearest - 1
  return nearest
}
