/** Number parsing and the fraction ↔ percent conversion for the settings forms. */

/** Removes float noise such as 0.07 * 100 = 7.000000000000001. */
export const clean = (x: number): number => Number(x.toPrecision(12))

export const fractionToPercent = (fraction: number): number => clean(fraction * 100)
export const percentToFraction = (percent: number): number => clean(percent / 100)

/** What an input shows for a number: no grouping, no noise. */
export const formatInput = (x: number): string => String(clean(x))

/**
 * Reads what a person typed. null: empty. NaN: not a number. A comma is a decimal point
 * ("0,5" from a phone keypad) unless it groups thousands ("25,000") or both separators appear.
 */
export function parseNumber(text: string): number | null {
  let t = text.replace(/[\s  _]/g, '')
  if (t === '') return null
  if (t.includes(',') && t.includes('.')) t = t.replaceAll(',', '')
  else if (/^[+-]?\d{1,3}(,\d{3})+$/.test(t)) t = t.replaceAll(',', '')
  else t = t.replace(',', '.')
  if (!/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t)) return NaN
  return Number(t)
}

/** Items separated by commas and/or whitespace. Lists use a full stop for decimals. */
export function parseList(text: string): string[] {
  return text.split(/[\s,]+/).filter((item) => item !== '')
}
