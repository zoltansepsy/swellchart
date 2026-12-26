/**
 * The names of the parts of a count's score (spec: Words and hints), for "Why this score". The key
 * is the engine's; `technical` is the term of the method, for the hint.
 */
export const SCORE_LABELS: Record<string, { label: string; technical: string }> = {
  w2_retrace: { label: 'Wave 2 pulled back a usual amount', technical: 'Wave 2 retracement' },
  w3_extension: { label: 'Wave 3 is long enough', technical: 'Wave 3 extension' },
  w4_retrace: { label: 'Wave 4 pulled back a usual amount', technical: 'Wave 4 retracement' },
  w5_length: { label: 'Wave 5 has a usual length', technical: 'Wave 5 length' },
  alternation: { label: 'Waves 2 and 4 differ in shape', technical: 'Alternation' },
  channel: { label: 'Stays inside its channel', technical: 'Channel' },
  momentum: { label: 'Momentum agrees', technical: 'RSI against price' },
  volume: { label: 'Volume agrees', technical: 'Volume per wave' },
  zigzag_b_retrace: {
    label: 'Wave B pulled back a usual amount (zigzag)',
    technical: 'Zigzag B retracement',
  },
  zigzag_c_vs_a: { label: 'Wave C is about as long as A (zigzag)', technical: 'Zigzag C vs A' },
  flat_b_retrace: { label: 'Wave B came back far enough (flat)', technical: 'Flat B retracement' },
  flat_c_vs_a: { label: 'Wave C is about as long as A (flat)', technical: 'Flat C vs A' },
  subdivision: { label: 'Smaller waves fit', technical: 'Subwave structure' },
  fit_with_parent: { label: 'Fits the larger count', technical: 'Fit with the larger count' },
  gap_confluence: { label: 'A gap lies at a target', technical: 'Gap confluence' },
  triangle_legs: { label: 'The swings get smaller', technical: 'Triangle legs' },
  diagonal_retrace: { label: 'Waves 2 and 4 fit a wedge', technical: 'Diagonal waves 2 and 4' },
  combination_legs: { label: 'The parts have similar size', technical: 'Combination legs' },
  penalty_running_flat: { label: 'Taken off: a rare kind of flat', technical: 'Running flat' },
  penalty_unresolved_subwaves: {
    label: 'Taken off: smaller waves not checked',
    technical: 'Unresolved subwaves',
  },
  soft_invalidation: {
    label: 'Taken off: a candle closed past a warning level',
    technical: 'Soft invalidation',
  },
}
