/** The market readings that are not normal and the release that is close, in words. */
import { useMarketNow, useReleaseNow } from '@/features/context/api'
import { chipWords } from '@/features/context/readings'
import { dueReleases, nextPerEvent, RELEASE_SHORT, whenText } from '@/features/context/releases'
import { baseSymbol } from '@/features/gaps/chart/markets'
import type { Instrument } from '@/lib/market'

const DAY = 24 * 60 * 60_000

export function useContextWords(instrument: Instrument) {
  const { data, now } = useReleaseNow()
  const { data: market } = useMarketNow()
  // The readings are Bitcoin's: beside another market's price they would read as that market's.
  const words = market && baseSymbol(instrument.symbol) === 'BTC' ? chipWords(market) : []
  const [due] = data ? dueReleases(data, now) : []
  const next = data ? nextPerEvent(data, now)[0] : undefined
  const release = due ?? (next && Date.parse(next.ts) - now <= DAY ? next : undefined)
  const calendar = release
    ? `${RELEASE_SHORT[release.event]} ${whenText(release, now)}`
    : data?.sources.some((s) => s.out_of_date)
      ? 'Calendar may be out of date'
      : null
  return {
    words: words.map((w) => w.text),
    calendar,
    due: Boolean(due),
    marked: words.some((w) => w.marked),
  }
}
