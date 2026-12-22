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

// ---- incremental ----------------------------------------------------------------------------

/** Float64Array that grows by doubling, so a stream tick allocates nothing. */
function grown(array: Float64Array, length: number): Float64Array {
  if (array.length >= length) return array
  const next = new Float64Array(Math.max(length, Math.ceil(array.length * 1.5), 64)).fill(NaN)
  next.set(array)
  return next
}

type Closes = (index: number) => number

/** The mean of `count` values ending at `end` (inclusive). */
function meanEnding(get: (i: number) => number, end: number, count: number): number {
  let total = 0
  for (let i = end - count + 1; i <= end; i++) total += get(i)
  return total / count
}

/**
 * RSI that keeps its RMA state per bar, so a change at bar `from` recomputes only `from` onward:
 * a stream tick costs one step instead of 50,000. The values equal `rsi()` exactly.
 */
export class RsiState {
  readonly period: number
  /** Valid up to `length`; capacity may be larger. */
  values: Float64Array = new Float64Array(0)
  length = 0
  private avgGain: Float64Array = new Float64Array(0)
  private avgLoss: Float64Array = new Float64Array(0)

  constructor(period = 14) {
    if (period < 1) throw new RangeError('period must be at least 1')
    this.period = period
  }

  /** Recomputes bars `from` to `length - 1` (the closes before `from` must be unchanged). */
  update(close: Closes, length: number, from = 0) {
    this.values = grown(this.values, length)
    this.avgGain = grown(this.avgGain, length)
    this.avgLoss = grown(this.avgLoss, length)
    const p = this.period
    const gain = (i: number) => Math.max(close(i) - close(i - 1), 0)
    const loss = (i: number) => Math.max(close(i - 1) - close(i), 0)
    for (let i = Math.max(0, from); i < length; i++) {
      if (i < p) {
        this.avgGain[i] = this.avgLoss[i] = this.values[i] = NaN
        continue
      }
      if (i === p) {
        this.avgGain[i] = meanEnding(gain, p, p)
        this.avgLoss[i] = meanEnding(loss, p, p)
      } else {
        this.avgGain[i] = this.avgGain[i - 1]! + (gain(i) - this.avgGain[i - 1]!) / p
        this.avgLoss[i] = this.avgLoss[i - 1]! + (loss(i) - this.avgLoss[i - 1]!) / p
      }
      const g = this.avgGain[i]!
      const l = this.avgLoss[i]!
      this.values[i] = l === 0 ? (g > 0 ? 100 : 50) : 100 - 100 / (1 + g / l)
    }
    this.length = length
  }
}

/** MACD with per-bar EMA state; see RsiState. The values equal `macd()` exactly. */
export class MacdState {
  readonly fast: number
  readonly slow: number
  readonly signalPeriod: number
  macd: Float64Array = new Float64Array(0)
  signal: Float64Array = new Float64Array(0)
  hist: Float64Array = new Float64Array(0)
  length = 0
  private emaFast: Float64Array = new Float64Array(0)
  private emaSlow: Float64Array = new Float64Array(0)

  constructor(fast = 12, slow = 26, signal = 9) {
    this.fast = fast
    this.slow = slow
    this.signalPeriod = signal
  }

  update(close: Closes, length: number, from = 0) {
    this.macd = grown(this.macd, length)
    this.signal = grown(this.signal, length)
    this.hist = grown(this.hist, length)
    this.emaFast = grown(this.emaFast, length)
    this.emaSlow = grown(this.emaSlow, length)
    const { fast, slow, signalPeriod: sp } = this
    const step = (prev: Float64Array, i: number, period: number, x: number): number => {
      if (i < period - 1) return NaN
      if (i === period - 1) return meanEnding(close, i, period)
      return prev[i - 1]! + (2 / (period + 1)) * (x - prev[i - 1]!)
    }
    for (let i = Math.max(0, from); i < length; i++) {
      const x = close(i)
      this.emaFast[i] = step(this.emaFast, i, fast, x)
      this.emaSlow[i] = step(this.emaSlow, i, slow, x)
      this.macd[i] = this.emaFast[i]! - this.emaSlow[i]!
      // The signal line starts at the first finite MACD value, bar slow - 1.
      const start = slow - 1
      if (i < start + sp - 1) this.signal[i] = NaN
      else if (i === start + sp - 1) this.signal[i] = meanEnding((k) => this.macd[k]!, i, sp)
      else
        this.signal[i] =
          this.signal[i - 1]! + (2 / (sp + 1)) * (this.macd[i]! - this.signal[i - 1]!)
      this.hist[i] = this.macd[i]! - this.signal[i]!
    }
    this.length = length
  }
}
