/**
 * The measured figure beside a share of the ranking, always with its sample size. It is shown only
 * while the API sends one (a valid calibration).
 */
import { label } from '@/features/help/terms'
import type { CalibratedLikelihood } from '@/lib/contract'

const percent = (v: number) => Math.round(v * 100)
const list = (items: readonly string[]) =>
  items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`

/** What the figure was counted on. */
export const calibratedName = (f: CalibratedLikelihood) =>
  f.basis === 'counts' ? label('calibrated') : 'Measured on past plans'

/** "Measured on past counts: 43% (214 cases)" */
export function CalibratedShort({ figure }: { figure: CalibratedLikelihood }) {
  return (
    <span className="price">
      {calibratedName(figure)}: {percent(figure.probability)}% (
      {figure.sample_size.toLocaleString('en-US')} cases)
    </span>
  )
}

function sentence(f: CalibratedLikelihood): string {
  const n = f.sample_size.toLocaleString('en-US')
  const share = `${percent(f.probability)}%`
  return f.basis === 'counts'
    ? `Of ${n} past counts that price decided, first shown at a similar share of the ranking, ${share} reached their first target before price broke the count.`
    : `Of ${n} past plans that were closed, made at a similar share of the ranking, ${share} reached the first target before the stop.`
}

/** The sentence and its small print. */
export function CalibratedText({ figure }: { figure: CalibratedLikelihood }) {
  return (
    <span className="block">
      {sentence(figure)}{' '}
      <span className="text-muted-foreground">
        95% interval {percent(figure.low)}–{percent(figure.high)}%. Counts overlap in time, so the
        true range is wider.
        {figure.pooled && ` Measured on ${list(figure.timeframes)} together.`}
        {figure.method === 'rescored' && ' Rescored with tuned weights, not replayed.'}
      </span>
    </span>
  )
}
