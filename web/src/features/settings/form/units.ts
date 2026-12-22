/** Number parsing and the fraction ↔ percent conversion for the settings forms. */

/** Removes float noise such as 0.07 * 100 = 7.000000000000001. */
export const clean = (x: number): number => Number(x.toPrecision(12))

export const fractionToPercent = (fraction: number): number => clean(fraction * 100)
export const percentToFraction = (percent: number): number => clean(percent / 100)

/** What an input shows for a number: no grouping, no noise. */
export const formatInput = (x: number): string => String(clean(x))

/**
 * Reads what a person typed. null: empty. NaN: not a number. A comma is a decimal point ("0,055"
 * from a phone keypad), so a fee is never read as 55. Only with `grouping` (Account equity, where
 * 25,000 is plausible) may commas group thousands: "25,000" and "25,000.50", but never a group
 * after a leading zero, and "1,234" stays 1234 only there.
 */
export function parseNumber(text: string, { grouping = false } = {}): number | null {
  // Spaces and underscores inside a number are ignored only where grouping is read.
  let t = grouping ? text.replace(/[\s\u00a0\u202f_]/g, '') : text.trim()
  if (t === '') return null
  if (grouping && /^[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?$/.test(t)) t = t.replaceAll(',', '')
  else t = t.replace(',', '.')
  if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t)) return NaN
  return Number(t)
}

/** Items separated by commas and/or whitespace. Lists use a full stop for decimals. */
export function parseList(text: string): string[] {
  return text.split(/[\s,]+/).filter((item) => item !== '')
}
