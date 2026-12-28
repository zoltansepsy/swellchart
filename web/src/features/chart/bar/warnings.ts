/**
 * Every warning and note of the phone's chart, in the order of the rows: each with the short text of
 * the row and the sentence or two that Details adds. Pure.
 */
import type { ChartPosition } from '@/features/account/queries'
import { stampText } from '@/features/account/text'
import { label } from '@/features/help/terms'
import type { Conflict } from '@/lib/analysis'

export interface Warning {
  /** Keeps a warning the same one while its words change; without it, the words say which it is. */
  id?: string
  text: string
  detail: string
}

export interface WarningsInput {
  price: readonly Warning[]
  /** The positions of this market. */
  positions: readonly ChartPosition[]
  positionsDrawn: boolean
  /** When the positions were read, if that is long ago. */
  readAt: string | null
  outage: { readAt: string; sizing: boolean } | null
  /** The last close stands past the invalid level of the count shown. */
  passed: { side: string; level: string } | null
  conflicts: readonly Conflict[]
  /** In a replay: the candle lengths the chart's counts disagree with. */
  replayDisagrees?: { with: readonly string[]; detail: string } | null
  market: readonly string[]
  calendar: string | null
  trend: { flat: boolean; limit: string; oldSince: string | null } | null
  others: readonly Warning[]
  updatesPaused: boolean
  road: string | null
  elsewhere: string | null
}

/** "Market mood: tense, crowded long": the mood words share one warning. */
export const moodText = (words: readonly string[]) =>
  `${label('market-mood')}: ${words.map((w) => w.toLowerCase()).join(', ')}`

function ownPosition(i: WarningsInput): Warning[] {
  const out: Warning[] = []
  const many = i.positions.length > 1
  for (const p of i.positions) {
    const whose = many ? `your ${p.side}` : 'your position'
    const noStop = !p.exits.some((e) => e.kind === 'stop')
    if (noStop && p.trailing) {
      out.push({
        text: `No fixed stop on ${whose}, only a trailing stop`,
        detail: 'A trailing stop moves with the price and may not be active yet.',
      })
    } else if (noStop) {
      out.push({
        text: `No stop on ${whose}`,
        detail: 'Nothing at Bybit closes it if the price goes against you.',
      })
    } else if (!p.stop_covers_all) {
      out.push({
        text: `The stop covers only part of ${whose}`,
        detail: 'The rest stays open after the stop is hit.',
      })
    }
  }
  if (i.positions.length > 0 && !i.positionsDrawn) {
    out.push({
      text: 'Your position is not drawn',
      detail: 'Its layer is switched off, so its levels are not on the chart.',
    })
  }
  if (i.positions.length > 0 && i.readAt) {
    out.push({
      text: `Your position was read ${stampText(i.readAt)}`,
      detail: 'That is long ago: its size, stop and risk may have changed since.',
    })
  }
  if (i.outage) {
    out.push({
      text: 'Bybit account not read, position alerts paused',
      detail: `Last read ${stampText(i.outage.readAt)}.${
        i.outage.sizing ? ' New plans are sized with the equity from then.' : ''
      }`,
    })
  }
  return out
}

/** One text per pair that disagrees: "1w up, 1d down". */
function disagreements(conflicts: readonly Conflict[]): Warning[] {
  const pairs = new Map<string, Warning>()
  for (const c of conflicts) {
    const text = `${c.higher_timeframe} ${c.higher_move}, ${c.lower_timeframe} ${c.lower_move}`
    if (!pairs.has(text)) pairs.set(text, { text, detail: c.summary })
  }
  return [...pairs.values()]
}

export function phoneWarnings(i: WarningsInput): { warnings: Warning[]; notes: Warning[] } {
  const warnings: Warning[] = [
    ...i.price,
    ...ownPosition(i),
    // A warning, so that the row shows it or counts it.
    ...(i.updatesPaused
      ? [
          {
            text: 'Live updates are paused',
            detail:
              'Counts, news and alerts wait for the connection. Account figures and risk are still read every minute.',
          },
        ]
      : []),
    ...(i.passed
      ? [
          {
            text: `Price closed ${i.passed.side} ${i.passed.level}, the level that cancels this count`,
            detail: 'The app checks the count again at its next analysis.',
          },
        ]
      : []),
    ...disagreements(i.conflicts),
    ...(i.replayDisagrees
      ? [
          {
            text: `Disagrees with ${i.replayDisagrees.with.join(', ')}`,
            detail: i.replayDisagrees.detail,
          },
        ]
      : []),
    ...(i.market.length > 0
      ? [
          {
            id: 'mood',
            text: moodText(i.market),
            detail:
              i.market.length > 1
                ? 'Readings of the Bitcoin market that are not normal. The Market mood card has the figures.'
                : 'A reading of the Bitcoin market that is not normal. The Market mood card has the figures.',
          },
        ]
      : []),
    ...(i.calendar
      ? [{ id: 'calendar', text: i.calendar, detail: 'Prices can move fast around a release.' }]
      : []),
    ...(i.trend?.oldSince
      ? [
          {
            text: `Trend filter as of ${i.trend.oldSince}`,
            detail: 'It could not be refreshed, so this is its state from then.',
          },
        ]
      : []),
    ...i.others,
  ]
  const notes: Warning[] = [
    ...(i.trend
      ? [
          {
            text: `${
              i.trend.flat
                ? 'Trend filter: flat, stand aside on the long side'
                : `Trend filter: up, size limit ${i.trend.limit}`
            }${i.trend.oldSince ? ' (old)' : ''}`,
            detail: i.trend.flat
              ? 'Risk control for longs. It says nothing about shorts and does not predict price.'
              : 'The largest long position the filter allows, as a share of your account without leverage.',
          },
        ]
      : []),
    ...(i.road ? [{ text: `Road map: ${i.road}`, detail: '' }] : []),
    ...(i.elsewhere ? [{ text: i.elsewhere, detail: '' }] : []),
  ]
  return { warnings, notes }
}
