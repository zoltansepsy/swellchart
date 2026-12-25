import type { ITimeScaleApi, Logical, Time } from 'lightweight-charts'

/**
 * The x of a logical index, also between two bars: the library's own `logicalToCoordinate`
 * answers 0 for a fraction. null on an empty time scale.
 */
export function logicalToX(
  time: Pick<ITimeScaleApi<Time>, 'logicalToCoordinate'>,
  logical: number,
): number | null {
  const at = Math.floor(logical)
  const x = time.logicalToCoordinate(at as Logical)
  const next = time.logicalToCoordinate((at + 1) as Logical)
  return x === null || next === null ? null : x + (logical - at) * (next - x)
}
