/** Number of decimals in a tick size's plain decimal form: 1 → 0, 0.25 → 2, 1e-8 → 8. */
export function decimalsForTick(tick: number): number {
  if (!Number.isFinite(tick) || tick <= 0) return 2
  const text = String(tick)
  const exponent = /e([+-]\d+)$/.exec(text)
  const mantissa = text.replace(/e[+-]\d+$/, '')
  const fraction = mantissa.split('.')[1]?.length ?? 0
  const e = exponent ? Number(exponent[1]) : 0
  return Math.max(0, fraction - e)
}

const priceFormats = new Map<number, Intl.NumberFormat>()

/** One cached formatter per decimals count: the chart formats thousands of axis labels. */
export function priceFormatter(decimals: number): Intl.NumberFormat {
  let format = priceFormats.get(decimals)
  if (!format) {
    format = new Intl.NumberFormat('en-US', {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    })
    priceFormats.set(decimals, format)
  }
  return format
}

/** Prices as 104,250.50: comma grouping, full stop decimals, until a display setting exists. */
export function formatPrice(value: number | null | undefined, decimals: number): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return priceFormatter(decimals).format(value)
}

const volumeFormat = new Intl.NumberFormat('en-US', {
  notation: 'compact',
  maximumFractionDigits: 1,
})

/** Compact volume: 1.2K, 3.4M. */
export function formatVolume(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return volumeFormat.format(value)
}

/** Signed percentage: +1.23% or −0.50% (a true minus sign). */
export function formatPct(value: number, decimals = 2): string {
  const text = Math.abs(value).toFixed(decimals)
  if (value > 0) return `+${text}%`
  if (value < 0 && Number(text) !== 0) return `−${text}%`
  return `${text}%`
}

/** 24-hour clock time on the same day as `now`, else the date and time ("21 Dec 14:05"). */
export function formatClock(iso: string, now: Date = new Date(), timeZone?: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  const day = (d: Date) =>
    new Intl.DateTimeFormat('en-GB', { timeZone, dateStyle: 'short' }).format(d)
  const time = new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(date)
  if (day(date) === day(now)) return time
  const dayMonth = new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
  }).format(date)
  return `${dayMonth} ${time}`
}
