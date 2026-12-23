/**
 * What a `backtest` live event says and where it leads. Alone in a file: the main bundle loads it
 * for the notification tray.
 */

type Payload = Record<string, unknown>

const ENDED = ['succeeded', 'failed', 'cancelled']
const FIT_ENDED = ['succeeded', 'failed']

const idOf = (value: unknown): number | null => {
  const n = typeof value === 'string' && /^\d+$/.test(value) ? Number(value) : value
  return typeof n === 'number' && Number.isSafeInteger(n) && n > 0 ? n : null
}

/**
 * Only the end of a run or a fit enters the tray: a long run sends hundreds of progress events,
 * which would push real alerts out of it.
 */
export function isTrayBacktestEvent(payload: Payload): boolean {
  const { kind, status } = payload
  if (kind === 'fit') return typeof status === 'string' && FIT_ENDED.includes(status)
  return typeof kind === 'string' && ENDED.includes(kind)
}

export function describeBacktestEvent(payload: Payload, refId: string | null): string | null {
  if (!isTrayBacktestEvent(payload)) return null
  if (payload.kind === 'fit') {
    const fit = idOf(payload.fit_id)
    if (fit === null) return null
    return `Calibration fit #${fit} ${payload.status === 'failed' ? 'failed' : 'finished'}`
  }
  const run = idOf(refId)
  if (run === null) return null
  if (payload.kind === 'succeeded') return `Backtest #${run} finished`
  if (payload.kind === 'failed') return `Backtest #${run} failed`
  return `Backtest #${run} was cancelled`
}

export function backtestEventHref(payload: Payload, refId: string | null): string | null {
  if (!isTrayBacktestEvent(payload)) return null
  if (payload.kind === 'fit') {
    const fit = idOf(payload.fit_id)
    return fit === null ? null : `/backtests/calibration/${fit}`
  }
  const run = idOf(refId)
  return run === null ? null : `/backtests/${run}`
}
