import { TF_SECONDS, type Bar } from '@/features/chart/candles'
import type { ScenarioDetail } from '@/features/scenarios/api'
import type { Scenario, Timeframe } from '@/lib/contract'

/** The slider walks the closes of this many of the newest closed bars. */
export const REPLAY_DOMAIN_BARS = 1000
/** Bars before the start when no count says where to begin. */
const DEFAULT_BARS_BACK = 100

/** Close times (ascending) of the last 1,000 closed bars of `tf`: `bar.time + tf <= now`. */
export function replayDomain(bars: readonly Bar[], tf: Timeframe, now: number): number[] {
  const step = TF_SECONDS[tf]
  let end = bars.length
  while (end > 0 && bars[end - 1]!.time + step > now) end--
  const out: number[] = []
  for (let i = Math.max(0, end - REPLAY_DOMAIN_BARS); i < end; i++) out.push(bars[i]!.time + step)
  return out
}

/** Index of the largest domain point at or before `t`, or 0 when `t` is before them all. */
export function snapIndex(domain: readonly number[], t: number): number {
  let lo = 0
  let hi = domain.length - 1
  let found = 0
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (domain[mid]! <= t) {
      found = mid
      lo = mid + 1
    } else hi = mid - 1
  }
  return found
}

/** The largest domain point at or before `t`, else the first. */
export function snapTime(domain: readonly number[], t: number): number {
  return domain[snapIndex(domain, t)] ?? t
}

/** One step from `t` along the domain, clamped to its ends. */
export function stepTime(domain: readonly number[], t: number, step: 1 | -1): number {
  if (domain.length === 0) return t
  const index = Math.min(domain.length - 1, Math.max(0, snapIndex(domain, t) + step))
  return domain[index]!
}

/** How many bars have closed at or before `t` (`bar.time + tf <= t`); bars are ascending. */
export function cutIndex(bars: readonly Bar[], tf: Timeframe, t: number): number {
  const step = TF_SECONDS[tf]
  let lo = 0
  let hi = bars.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (bars[mid]!.time + step <= t) lo = mid + 1
    else hi = mid
  }
  return lo
}

/**
 * The timeframe whose bars the slider steps: the selected count's, when its chart is on screen,
 * otherwise the main one.
 */
export function stepTimeframe({
  selected,
  visible,
  main,
}: {
  selected: Scenario | null
  visible: readonly Timeframe[]
  main: Timeframe
}): Timeframe {
  return selected && visible.includes(selected.timeframe) ? selected.timeframe : main
}

/**
 * Where replay starts: the selected count's first stored snapshot when its detail is cached and
 * inside the domain (so you watch it evolve), else 100 bars back. Null for an empty domain.
 */
export function initialReplayTime(
  domain: readonly number[],
  detail: ScenarioDetail | undefined,
): number | null {
  if (domain.length === 0) return null
  const first = detail?.history[0]?.as_of
  if (first) {
    const t = Date.parse(first) / 1000
    if (Number.isFinite(t) && t >= domain[0]!) return snapTime(domain, t)
  }
  return domain[Math.max(0, domain.length - DEFAULT_BARS_BACK)]!
}
