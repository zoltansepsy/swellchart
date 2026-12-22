export interface SwipePoint {
  x: number
  y: number
  /** Milliseconds. */
  t: number
}

const DISTANCE = 48
const FLICK_DISTANCE = 24
const FLICK_VELOCITY = 0.5

/**
 * Which way a horizontal drag on the timeframe strip goes: `1` (the next higher timeframe: the
 * strip runs 15m to 1w from left to right, so a swipe left), `-1` (a swipe right) or `0`.
 * A drag counts at 48 px, or 24 px when fast (0.5 px/ms), and only when mostly horizontal.
 */
export function swipeDirection(start: SwipePoint, end: SwipePoint): 1 | -1 | 0 {
  const dx = end.x - start.x
  const dy = end.y - start.y
  const far = Math.abs(dx)
  if (far <= 1.5 * Math.abs(dy)) return 0
  const elapsed = Math.max(1, end.t - start.t)
  const quick = far >= FLICK_DISTANCE && far / elapsed >= FLICK_VELOCITY
  if (far < DISTANCE && !quick) return 0
  return dx < 0 ? 1 : -1
}
