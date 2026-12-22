import { capitalize, formatWaveRefs } from '@/features/scenarios/notation'
import type { Degree } from '@/lib/contract'

/**
 * Text that mentions waves, in the degree's notation. Screen readers get the engine's plain labels
 * ("wave 3"), because they read "(iii)" and "③" badly.
 */
export function WaveText({
  text,
  degree,
  capital = false,
}: {
  text: string
  degree: Degree
  capital?: boolean
}) {
  const shown = formatWaveRefs(text, degree)
  const fix = (t: string) => (capital ? capitalize(t) : t)
  if (shown === text) return <>{fix(text)}</>
  return (
    <>
      <span aria-hidden>{fix(shown)}</span>
      <span className="sr-only">{fix(text)}</span>
    </>
  )
}
