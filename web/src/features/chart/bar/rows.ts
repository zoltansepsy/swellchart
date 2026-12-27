/**
 * The rows from the top, on each side of the chart. To have the candle lengths above it, move
 * 'lengths' to `above`.
 */
export const PHONE_ROWS = {
  above: ['facts', 'warnings'],
  below: ['lengths', 'position', 'peek'],
} as const

export type PhoneRow = (typeof PHONE_ROWS)['above' | 'below'][number]
export type PhoneSlots = Partial<Record<PhoneRow, HTMLElement | null>>
