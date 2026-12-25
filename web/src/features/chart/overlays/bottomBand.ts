/**
 * The bottom edge of the price pane, in pixels, in rows that never cover one another: the trend
 * filter's strip along the edge, the release names above it (`ABOVE_STRIP`), the news marks above
 * those (`ABOVE_RELEASES`). A row keeps its place also while the layers below it are off.
 */
export const STRIP_GAP = 2
export const STRIP_MAX_HEIGHT = 7
/** How far above the edge the next layer's lowest pixel is. */
export const ABOVE_STRIP = STRIP_GAP + STRIP_MAX_HEIGHT + 3

/** The release names lie in a row of this height, from `ABOVE_STRIP` up. */
export const RELEASE_LABEL_HEIGHT = 12
/** How far above the edge the news marks' lowest pixel is. */
export const ABOVE_RELEASES = ABOVE_STRIP + RELEASE_LABEL_HEIGHT + 3
/** The height of a news mark. */
export const NEWS_SIZE = 14
