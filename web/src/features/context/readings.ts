/**
 * What the app says about the market readings. Pure. It describes the present against the last 30
 * days and says nothing about what follows.
 */
import { formatClock } from '@/lib/format'
import type {
  CrowdWord,
  MarketContext,
  MarketPoint,
  MarketReading,
  RatioSource,
  VolatilityWord,
} from '@/lib/marketContext'

export const SOURCE_NAMES: Record<RatioSource, string> = { binance: 'Binance', bybit: 'Bybit' }

export const CROWD_WORDS: Record<CrowdWord, string> = {
  crowded_long: 'Crowded long',
  normal: 'Normal',
  crowded_short: 'Crowded short',
}

export const VOLATILITY_WORDS: Record<VolatilityWord, string> = {
  calm: 'Calm',
  normal: 'Normal',
  tense: 'Tense',
}

/** As the server has it (`OLD_AFTER` in market_context/readings.py): change both together. */
const OLD_AFTER = 3 * 60 * 60_000

function aged<R extends MarketReading<CrowdWord | VolatilityWord>>(reading: R, now: number): R {
  if (!reading.at || now - Date.parse(reading.at) <= OLD_AFTER) return reading
  return { ...reading, reading: null, missing: 'old' }
}

/** The server's answer as of `now`: it gives no word to a value over 3 hours old. */
export const agedContext = (data: MarketContext, now: number): MarketContext => ({
  ...data,
  crowd: aged(data.crowd, now),
  volatility: aged(data.volatility, now),
})

/** The words that stand out. Never a bull or bear colour: that would read as a signal. */
export const isMarked = (word: CrowdWord | VolatilityWord): boolean =>
  word !== 'normal' && word !== 'calm'

export const formatRatio = (value: number): string => value.toFixed(2)
export const formatIndex = (value: number): string => value.toFixed(1)

/** What is wrong with a reading, one sentence each; none when all is well. */
export function readingNotes(
  reading: MarketReading<CrowdWord | VolatilityWord>,
  source: string,
  now: Date,
  advice = '',
): string[] {
  const notes: string[] = []
  if (reading.missing === 'short_history') notes.push('Not enough history yet.')
  if (reading.missing === 'old' && reading.at)
    notes.push(`Last value ${formatClock(reading.at, now)}: not up to date.`)
  if (reading.error === 'refused') notes.push(`${source} refuses this server.${advice}`)
  // A passing fault is said only once it shows: no value, or an old one.
  else if (reading.error && (reading.value === null || reading.missing === 'old'))
    notes.push(
      reading.error === 'changed'
        ? `${source} could not be read: its answer has changed.`
        : `${source} could not be read.`,
    )
  else if (reading.missing === 'never_read') notes.push('Not read yet.')
  return notes
}

/** The history line in words, for those who cannot see it. */
export function historySentence(
  history: MarketPoint[],
  mean: number,
  format: (value: number) => string,
): string {
  const values = history.map((p) => p.value)
  const span = Date.parse(history.at(-1)!.ts) - Date.parse(history[0]!.ts)
  const days = Math.max(1, Math.round(span / 86_400_000))
  return (
    `${days} ${days === 1 ? 'day' : 'days'}: from ${format(Math.min(...values))} ` +
    `to ${format(Math.max(...values))}, average ${format(mean)}`
  )
}

/** The words worth a place in the chart's legend: those that are not "Normal". */
export function chipWords({ crowd, volatility }: MarketContext) {
  const words: { text: string; marked: boolean }[] = []
  if (crowd.reading && crowd.reading !== 'normal')
    words.push({ text: CROWD_WORDS[crowd.reading], marked: isMarked(crowd.reading) })
  if (volatility.reading && volatility.reading !== 'normal')
    words.push({ text: VOLATILITY_WORDS[volatility.reading], marked: isMarked(volatility.reading) })
  return words
}
