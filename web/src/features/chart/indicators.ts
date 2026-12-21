/**
 * RSI and MACD in the browser, with the same TradingView (Pine) definitions as
 * backend/src/swellchart/indicators.py: EMA and RMA are seeded with the simple mean of their first
 * `period` values, starting at the first finite input. NaN marks warm-up. Change both together.
 */

function seededSmooth(values: ArrayLike<number>, period: number, alpha: number): Float64Array {
  if (period < 1) throw new RangeError('period must be at least 1')
  const out = new Float64Array(values.length).fill(NaN)
  let start = 0
  while (start < values.length && !Number.isFinite(values[start]!)) start++
  let current = NaN
  let total = 0
  for (let i = start; i < values.length; i++) {
    const x = values[i]!
    if (Number.isNaN(current)) {
      total += x
      if (i - start + 1 === period) {
        current = total / period
        out[i] = current
      }
    } else {
      current += alpha * (x - current)
      out[i] = current
    }
  }
  return out
}

/** Wilder's moving average. */
export function rma(values: ArrayLike<number>, period: number): Float64Array {
  return seededSmooth(values, period, 1 / period)
}

export function ema(values: ArrayLike<number>, period: number): Float64Array {
  return seededSmooth(values, period, 2 / (period + 1))
}

export function rsi(closes: ArrayLike<number>, period = 14): Float64Array {
  const n = closes.length
  const gains = new Float64Array(n).fill(NaN)
  const losses = new Float64Array(n).fill(NaN)
  for (let i = 1; i < n; i++) {
    const change = closes[i]! - closes[i - 1]!
    gains[i] = Math.max(change, 0)
    losses[i] = Math.max(-change, 0)
  }
  const avgGain = rma(gains, period)
  const avgLoss = rma(losses, period)
  const out = new Float64Array(n).fill(NaN)
  for (let i = 0; i < n; i++) {
    const g = avgGain[i]!
    const l = avgLoss[i]!
    if (Number.isNaN(g) || Number.isNaN(l)) continue
    out[i] = l === 0 ? (g > 0 ? 100 : 50) : 100 - 100 / (1 + g / l)
  }
  return out
}

export interface MacdResult {
  macd: Float64Array
  signal: Float64Array
  hist: Float64Array
}

export function macd(closes: ArrayLike<number>, fast = 12, slow = 26, signal = 9): MacdResult {
  const f = ema(closes, fast)
  const s = ema(closes, slow)
  const line = new Float64Array(closes.length)
  for (let i = 0; i < line.length; i++) line[i] = f[i]! - s[i]!
  const sig = ema(line, signal)
  const hist = new Float64Array(line.length)
  for (let i = 0; i < hist.length; i++) hist[i] = line[i]! - sig[i]!
  return { macd: line, signal: sig, hist }
}
