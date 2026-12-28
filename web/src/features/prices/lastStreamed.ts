/**
 * When each market's price stream last sent anything, ms. Apart from the candle length: a stream of
 * another length brings the same price.
 */
const seen = new Map<string, number>()

export const noteStreamed = (instrument: string): void => void seen.set(instrument, Date.now())

export const lastStreamedAt = (instrument: string): number | null => seen.get(instrument) ?? null
