/**
 * The measured figure beside a share of the ranking, always with its sample size. It is shown only
 * while the API sends one (a valid calibration).
 */
import { Hint } from '@/components/Hint'
import { calibratedName } from '@/features/scenarios/plain'
import type { CalibratedLikelihood } from '@/lib/contract'

const percent = (v: number) => Math.round(v * 100)
const list = (items: readonly string[]) =>
  items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`

/** "Measured on past counts: 43% reached target 1 (214 cases)", with its hint. */
export function CalibratedShort({ figure }: { figure: CalibratedLikelihood }) {
  const what = figure.basis === 'counts' ? 'reached target 1' : 'reached target 1 before the stop'
  return (
    <>
      <span className="price">
        {calibratedName(figure)}: {percent(figure.probability)}% {what} (
        {figure.sample_size.toLocaleString('en-US')} cases)
      </span>{' '}
      {/* Pressable on a card that is one big button. */}
      <Hint term="calibrated" bare className="[&_[data-hint]]:z-10" />
    </>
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
