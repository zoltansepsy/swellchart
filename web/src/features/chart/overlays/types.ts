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

/** A tag on the right price scale. Higher `priority` survives de-cluttering. */
export interface PriceTag {
  id: string
  price: number
  tone: Tone
  label?: string
  /** Suggested: invalidation 40, nearest gap 30, targets 20 and 19, plan levels 10. */
  priority: number
}

/** The three distance slots of the crosshair readout, in display order. */
export type ReadoutSlot = 'invalidation' | 'target' | 'gap'
export const READOUT_SLOTS: readonly ReadoutSlot[] = ['invalidation', 'target', 'gap']

export interface ReadoutLevel {
  price: number
  label?: string
}

/** One registered provider: several overlays can fill the same slot. */
export interface ReadoutEntry {
  slot: ReadoutSlot
  provider: ReadoutProvider
}

/** Returns the level to show for a reference price (the crosshair's, else the current price). */
export type ReadoutProvider = (ref: number) => ReadoutLevel | null
