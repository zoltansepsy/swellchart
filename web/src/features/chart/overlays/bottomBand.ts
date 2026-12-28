/**
 * The bottom edge of the price pane, in pixels, in rows that never cover one another: the trend
 * filter's strip along the edge with its name (a label, higher than the strip), the release names above it (`ABOVE_STRIP`), the news marks above
 * those (`ABOVE_RELEASES`). A row keeps its place also while the layers below it are off.
 */
import { SPOT_HEIGHT } from '@/features/chart/overlays/labels/layout'

export const STRIP_GAP = 2
export const STRIP_MAX_HEIGHT = 7
/** How far above the edge the next layer's lowest pixel is. */
export const ABOVE_STRIP = STRIP_GAP + SPOT_HEIGHT + 3

/** The release names lie in a row of this height, a label's, from `ABOVE_STRIP` up. */
export const RELEASE_LABEL_HEIGHT = SPOT_HEIGHT
/** How far above the edge the news marks' lowest pixel is. */
export const ABOVE_RELEASES = ABOVE_STRIP + RELEASE_LABEL_HEIGHT + 3

/** What the rows up to the release names, and up to the news marks, take off the bottom. */
export const RELEASE_ROW = ABOVE_STRIP + RELEASE_LABEL_HEIGHT + 4
export const NEWS_ROW = ABOVE_RELEASES + SPOT_HEIGHT + 4
