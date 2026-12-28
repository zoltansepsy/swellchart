/** Colour tones an overlay can use; they resolve to design tokens through `ChartColors.tone`. */
export type Tone =
  | 'invalidation'
  | 'target'
  | 'gap-cme'
  | 'gap-fvg'
  | 'accent'
  | 'warning'
  | 'bull'
  | 'bear'
  | 'muted'
  | 'scenario-1'
  | 'scenario-2'
  | 'scenario-3'
  | 'scenario-4'
  | 'scenario-5'

/** The three distance slots of the crosshair readout, in display order. */
export type ReadoutSlot = 'invalidation' | 'target' | 'gap'
export const READOUT_SLOTS: readonly ReadoutSlot[] = ['invalidation', 'target', 'gap']

export interface ReadoutLevel {
  price: number
  label?: string
  /** Said instead of the distance, such as "already reached". */
  note?: string
  /** The level is broken: the whole of it is a warning. */
  warn?: boolean
  /** Said instead of name and price. */
  text?: string
}

/** One registered provider: several overlays can fill the same slot. */
export interface ReadoutEntry {
  slot: ReadoutSlot
  provider: ReadoutProvider
}

/** Returns the level to show for a reference price (the crosshair's, else the current price). */
export type ReadoutProvider = (ref: number) => ReadoutLevel | null
