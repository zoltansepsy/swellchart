/**
 * The measured figure beside a relative likelihood, always with its sample size. It is shown only
 * while the API sends one (a valid calibration).
 */
import type { CalibratedLikelihood } from '@/lib/contract'

const percent = (v: number) => Math.round(v * 100)
const list = (items: readonly string[]) =>
  items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`

/** "Calibrated 43% · n 214" */
export function CalibratedShort({ figure }: { figure: CalibratedLikelihood }) {
  return (
    <span className="price">
      Calibrated {percent(figure.probability)}% · n {figure.sample_size.toLocaleString('en-US')}
    </span>
  )
}

function sentence(f: CalibratedLikelihood): string {
  const n = f.sample_size.toLocaleString('en-US')
  const share = `${percent(f.probability)}%`
  return f.basis === 'counts'
    ? `Of ${n} past counts that price decided, first shown at a similar likelihood, ${share} reached their first target before price broke the count.`
    : `Of ${n} past plans that were closed, made at a similar likelihood, ${share} reached the first target before the stop.`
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
