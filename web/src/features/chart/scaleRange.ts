/**
 * The phone chart's price scale: the candles first. Pure, so that the rule can be tested: a level
 * is pulled into the picture only while the candles keep most of its height.
 */
export interface PriceRange {
  min: number
  max: number
}

/** The candles' share of the free height that a level may not take away. */
export const CANDLE_SHARE = 0.6

const widen = (r: PriceRange, price: number): PriceRange => ({
  min: Math.min(r.min, price),
  max: Math.max(r.max, price),
})

/**
 * `candles`: the high and low of the visible ones. `wanted`: levels in the order they are pulled
 * in; one that does not fit is skipped and the next is tried. `asked`: what the user asked to see,
 * shown whatever it costs. `log`: the scale is logarithmic, so shares are measured in logs.
 */
export function scaleRange(
  candles: PriceRange,
  wanted: readonly (number | null | undefined)[],
  asked: readonly number[] = [],
  log = false,
): PriceRange {
  const at = (price: number) => (log ? Math.log(price) : price)
  const height = (r: PriceRange) => at(r.max) - at(r.min)
  const own = height(candles)
  let range = candles
  for (const price of wanted) {
    if (price === null || price === undefined || !(price > 0)) continue
    const next = widen(range, price)
    // Candles without any height (one flat bar) have no share to keep: nothing is pulled in.
    if (height(next) === height(range) || (own > 0 && own >= CANDLE_SHARE * height(next)))
      range = next
  }
  return asked.filter((p) => p > 0).reduce(widen, range)
}
