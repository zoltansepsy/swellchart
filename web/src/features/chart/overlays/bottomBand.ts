/**
 * The bottom edge of the price pane, in pixels. The trend filter's strip lies along it; whatever
 * else is drawn there starts at `ABOVE_STRIP`, so that neither hides the other.
 */
export const STRIP_GAP = 2
export const STRIP_MAX_HEIGHT = 7
/** How far above the edge the next layer's lowest pixel is. */
export const ABOVE_STRIP = STRIP_GAP + STRIP_MAX_HEIGHT + 3
