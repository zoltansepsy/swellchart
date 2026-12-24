import type { Bin, CurveBlock } from '@/lib/calibration'

const ENDS: [end: number, step: number][] = [
  [0.2, 0.05],
  [0.5, 0.1],
  [1, 0.25],
]

/** The likelihood axis: relative likelihoods are small, calibration curves may run to 100%. */
export function xAxis(bins: Bin[], blocks: CurveBlock[] = []): { end: number; ticks: number[] } {
  const highest = Math.max(0, ...bins.map((b) => b.high), ...blocks.map((b) => b.high))
  const [end, step] = ENDS.find(([end]) => end >= highest - 1e-9) ?? ENDS.at(-1)!
  const ticks = Array.from({ length: Math.round(end / step) + 1 }, (_, i) => i * step)
  return { end, ticks }
}
