/**
 * The rows from the top, on each side of the chart. To have the candle lengths above it, move
 * 'lengths' to `above`.
 */
export const PHONE_ROWS = {
  // 'view': what "Whole count" says about the chart, with its buttons.
  above: ['facts', 'warnings', 'view'],
  below: ['lengths', 'position', 'peek'],
} as const

/** A turned phone has one line instead: the price and the first warning. */
export type PhoneRow = (typeof PHONE_ROWS)['above' | 'below'][number] | 'line'
export type PhoneSlots = Partial<Record<PhoneRow, HTMLElement | null>>

/** The rows above the chart of a tablet or a desktop. */
export type DesktopRow = 'market' | 'counts' | 'facts' | 'view'
export type DesktopSlots = Partial<Record<DesktopRow, HTMLElement | null>>
