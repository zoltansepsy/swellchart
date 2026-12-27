import type { GapMarkets } from '@/features/gaps/settings'
import type { Timeframe } from '@/lib/contract'
import type {
  CurvePoint,
  FillRate,
  GapKind,
  GapStats,
  GapStatsGroup,
  GapStatsQuery,
  GapTier,
  StatsDim,
} from '@/lib/gaps'

export type PopulationId = 'session' | 'saturday' | 'daily' | `fvg-${Timeframe}`

export interface Population {
  id: PopulationId
  label: string
  kind: GapKind
  tier: GapTier
  tf: Timeframe | null
}

/** The gap types a market has: session, Saturday window and daily breaks for CME, FVGs per timeframe otherwise. */
export function populationsFor(market: string, markets: GapMarkets): Population[] {
  if (markets.cme.includes(market)) {
    return [
      {
        id: 'session',
        label: 'Weekend and holiday gaps',
        kind: 'cme_session',
        tier: 'primary',
        tf: null,
      },
      {
        id: 'saturday',
        label: 'Saturday pause gaps',
        kind: 'maintenance',
        tier: 'primary',
        tf: null,
      },
      { id: 'daily', label: 'Daily pause gaps', kind: 'maintenance', tier: 'minor', tf: null },
    ]
  }
  return markets.fvgTimeframes.map((tf) => ({
    id: `fvg-${tf}` as const,
    label: `Fair value gaps, ${tf} candles`,
    kind: 'fvg' as const,
    tier: 'minor' as const,
    tf,
  }))
}

export type Split = 'none' | 'direction' | 'size'

export function statsQuery(market: string, p: Population, split: Split): GapStatsQuery {
  const extra: StatsDim[] =
    split === 'direction' ? ['direction'] : split === 'size' ? ['size_bucket'] : []
  return {
    instrument: [market],
    kind: [p.kind],
    tier: [p.tier],
    tf: p.tf ? [p.tf] : undefined,
    group_by: ['instrument', 'kind', 'tier', 'tf', ...extra],
    curve: true,
  }
}

export type SeriesTone = 'gap-cme' | 'gap-fvg' | 'bull' | 'bear'

export interface SeriesStyle {
  tone: SeriesTone
  opacity: number
  dash: string | undefined
}

export interface SurvivalSeries {
  key: string
  label: string
  group: GapStatsGroup
  style: SeriesStyle
}

export function buildSeries(stats: GapStats, p: Population, split: Split): SurvivalSeries[] {
  const tone: SeriesTone = p.kind === 'fvg' ? 'gap-fvg' : 'gap-cme'
  const groups = stats.groups
  if (split === 'direction') {
    const out: SurvivalSeries[] = []
    const up = groups.find((g) => g.key.direction === 'up')
    const down = groups.find((g) => g.key.direction === 'down')
    if (up)
      out.push({
        key: 'up',
        label: 'Up gaps',
        group: up,
        style: { tone: 'bull', opacity: 1, dash: undefined },
      })
    // Two cues, not colour alone: the down series is dashed.
    if (down)
      out.push({
        key: 'down',
        label: 'Down gaps',
        group: down,
        style: { tone: 'bear', opacity: 1, dash: '6 4' },
      })
    return out
  }
  if (split === 'size') {
    const present = groups
      .filter((g) => g.key.size_bucket !== null)
      .sort((a, b) => a.key.size_bucket! - b.key.size_bucket!)
    return present.map((group, rank) => ({
      key: `size-${group.key.size_bucket}`,
      label:
        stats.size_buckets.find((b) => b.index === group.key.size_bucket)?.label ??
        `Size ${group.key.size_bucket}`,
      group,
      // A sequential ramp: larger gaps are stronger.
      style: {
        tone,
        opacity: 0.35 + (0.65 * rank) / Math.max(1, present.length - 1),
        dash: rank % 2 === 0 ? undefined : '2 3',
      },
    }))
  }
  const group = groups[0]
  return group
    ? [{ key: 'all', label: p.label, group, style: { tone, opacity: 1, dash: undefined } }]
    : []
}

export const MIN_SECONDS = 60

/** The curve as plotted: starts at (60 s, 100%), and no x below 60 s (the axis is logarithmic). */
export function stepPoints(curve: CurvePoint[]): { x: number; y: number }[] {
  return [
    { x: MIN_SECONDS, y: 1 },
    ...curve.map((p) => ({ x: Math.max(MIN_SECONDS, p.seconds), y: p.survival })),
  ]
}

/** How long a group was followed: its "to date" horizon, else its curve's last step. */
export function followUp(group: GapStatsGroup): number {
  const toDate = group.rates.find((r) => r.horizon === 'to_date')?.seconds
  return toDate ?? group.curve?.at(-1)?.seconds ?? 0
}

/** The axis follows the data: the longest follow-up of the groups drawn, at least an hour. */
export function xDomain(series: readonly SurvivalSeries[]): [number, number] {
  let max = 3600
  for (const s of series) max = Math.max(max, followUp(s.group))
  return [MIN_SECONDS, max]
}

const TICKS: [number, string][] = [
  [3600, '1h'],
  [86_400, '1d'],
  [604_800, '1w'],
  [2_592_000, '30d'],
  [7_776_000, '90d'],
  [31_536_000, '1y'],
  [94_608_000, '3y'],
]

export function xTicks(domain: [number, number]): { value: number; label: string }[] {
  return TICKS.filter(([v]) => v >= domain[0] && v <= domain[1]).map(([value, label]) => ({
    value,
    label,
  }))
}

const HORIZON_LABEL: Record<FillRate['horizon'], string> = {
  '24h': '24 h',
  '7d': '7 d',
  '30d': '30 d',
  '90d': '90 d',
  to_date: 'to date',
}
export const horizonLabel = (h: FillRate['horizon']) => HORIZON_LABEL[h]

export function rateCell(r: FillRate): { text: string; sample: number; title: string } {
  const text = r.rate === null ? '—' : `${(r.rate * 100).toFixed(r.rate < 0.1 ? 1 : 0)}%`
  if (r.horizon === 'to_date') {
    return {
      text,
      sample: r.filled + r.censored,
      title: `${r.filled} filled, ${r.censored} still open (censored)`,
    }
  }
  const h = HORIZON_LABEL[r.horizon]
  return {
    text,
    sample: r.filled + r.beyond,
    title: `${r.filled} filled by ${h}, ${r.censored} still open but younger than ${h} (censored), ${r.beyond} followed past ${h} unfilled`,
  }
}
