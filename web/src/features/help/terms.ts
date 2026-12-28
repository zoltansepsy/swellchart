/**
 * The words of the app: one per thing (spec: Words and hints). A label in the interface comes from
 * here; the hint and the longer text of each term are in `termTexts.ts`, which is loaded when the
 * browser is idle. This file is part of the entry script, so it stays small.
 */
interface Term {
  /** As shown. */
  label: string
  /** For the chart, where room is short. */
  short?: string
  /** What its numbers are counted in. */
  unit?: string
}

export const TERMS = {
  // Price and chart
  'price-now': { label: 'Price now', unit: 'quote currency' },
  change: { label: 'today / in this hour', unit: '%' },
  candle: { label: 'Candle' },
  timeframe: { label: 'Candle length' },
  open: { label: 'Open', unit: 'price' },
  high: { label: 'High', unit: 'price' },
  low: { label: 'Low', unit: 'price' },
  close: { label: 'Close', unit: 'price' },
  volume: { label: 'Volume', unit: 'coins, contracts' },
  'price-spike': { label: 'Unconfirmed spike' },
  spot: { label: 'Spot' },
  perpetual: { label: 'Perpetual' },
  cme: { label: 'CME futures' },
  approx: { label: '≈' },
  'price-difference': { label: 'Price difference', unit: 'price' },
  rsi: { label: 'RSI', unit: '0–100' },
  macd: { label: 'MACD', unit: 'price' },
  swing: { label: 'Swing point' },
  'log-scale': { label: 'Log scale' },
  layers: { label: 'Layers' },
  replay: { label: 'Replay' },
  'four-charts': { label: '4 charts' },
  'more-labels': { label: 'More labels' },
  'off-screen': { label: '↑ or ↓ beside a name' },
  stale: { label: 'No new data' },
  'late-data': { label: 'arrives late', unit: 'hours' },
  times: { label: 'Times' },
  view: { label: 'View' },

  // Wave counts
  'wave-count': { label: 'Wave count' },
  'whole-count': { label: 'Whole count' },
  'main-count': { label: 'Main wave count' },
  impulse: { label: 'Impulse' },
  zigzag: { label: 'Zigzag' },
  flat: { label: 'Flat' },
  triangle: { label: 'Triangle' },
  diagonal: { label: 'Diagonal' },
  combination: { label: 'Combination' },
  'wave-number': { label: 'Wave 1, 2, 3 …' },
  degree: { label: 'Size of the wave' },
  ranking: { label: 'Share of the ranking', unit: '%' },
  calibrated: { label: 'Measured on past counts', unit: '%, cases' },
  invalid: { label: 'Invalid below / Invalid above', short: 'Invalid', unit: 'price' },
  target: { label: 'Target 1, Target 2', short: 'Target', unit: 'price area' },
  'target-passed': { label: 'Already reached' },
  'last-changed': { label: 'Last changed' },
  'target-basis': { label: 'Why there' },
  'target-strength': { label: 'Strength of the area' },
  score: { label: 'Score', unit: '0–1' },
  'different-ways': { label: '1 day and 4h point different ways' },
  'next-move': { label: 'Next move', unit: 'up, down' },
  'count-status': { label: 'Status of a count' },
  'count-tree': { label: 'Larger and smaller waves' },
  'count-changes': { label: 'How this count changed' },

  // Gaps
  'cme-gap': { label: 'CME gap', unit: 'price area' },
  'fair-value-gap': { label: 'Fair value gap', unit: 'price area' },
  'fills-at': { label: 'Fills at', unit: 'price' },
  filled: { label: 'Filled so far', unit: '%' },
  away: { label: 'Away from price', unit: '%' },
  'gap-age': { label: 'Open for', unit: 'days' },
  'gap-kind': { label: 'Kind of gap' },
  'minor-gap': { label: 'Minor gap' },
  'fill-rate': { label: 'Filled within 7 days', unit: '%, gaps' },
  'furthest-away': { label: 'Furthest away', unit: 'price' },

  // Plans and money
  plan: { label: 'Trade plan' },
  'plan-status': { label: 'Status of a plan' },
  setup: { label: 'Kind of plan' },
  'long-short': { label: 'Long / Short' },
  entry: { label: 'Entry', unit: 'price' },
  stop: { label: 'Stop', unit: 'price' },
  liquidation: { label: 'Liquidation', unit: 'price' },
  leverage: { label: 'Leverage', unit: '×' },
  margin: { label: 'Margin', unit: 'USD' },
  'isolated-margin': { label: 'Isolated margin' },
  'auto-add-margin': { label: 'Auto-add margin' },
  size: { label: 'Size', unit: 'BTC' },
  'position-value': { label: 'Worth', unit: 'USD' },
  'planned-risk': { label: 'Planned risk', unit: 'USD, %' },
  'at-risk': { label: 'At risk', unit: 'USD' },
  'reward-to-risk': { label: 'Reward to risk', unit: 'to 1' },
  r: { label: 'times the risk', unit: '×' },
  ruler: { label: 'Risk ruler' },
  funding: { label: 'Funding', unit: 'USD' },
  fees: { label: 'Fees and slippage', unit: 'USD' },
  equity: { label: 'Account equity', unit: 'USD' },
  'portfolio-guard': { label: 'Portfolio guard', unit: 'USD, %' },
  'against-trend': { label: 'Against the larger trend' },
  expires: { label: 'Expires', unit: 'candles, time' },
  'mark-price': { label: 'Mark price', unit: 'price' },
  unrealised: { label: 'Unrealised result', unit: 'coin' },
  'your-size': { label: 'Your size', unit: 'BTC' },
  'your-position': { label: 'Your position' },
  'your-entry': { label: 'Your entry', unit: 'price' },
  'your-stop': { label: 'Your stop', unit: 'price' },
  'your-take-profit': { label: 'Your take profit', short: 'Take profit', unit: 'price' },
  'your-liquidation': { label: 'Your liquidation', short: 'Liquidation', unit: 'price' },

  // Market mood, releases, news, trend
  'market-mood': { label: 'Market mood' },
  'market-cap': { label: 'Total crypto market cap', unit: 'USD' },
  'long-to-short': { label: 'Long to short accounts', unit: 'accounts per account' },
  'expected-swings': { label: 'Expected swings', unit: '% a year' },
  'reading-curve': { label: 'Small curve' },
  release: { label: 'Release', unit: 'time' },
  cpi: { label: 'Inflation (CPI)' },
  jobs: { label: 'Jobs report' },
  fed: { label: 'Fed decision' },
  'news-mark': { label: 'News', unit: 'headlines' },
  received: { label: 'Received', unit: 'time' },
  post: { label: 'Post' },
  'not-live': { label: 'Not received live' },
  'fast-news': { label: 'Fast news' },
  'sudden-move': { label: 'Sudden move' },
  'usual-move': { label: 'Usual move', unit: '%' },
  'price-after': { label: 'Price after', unit: 'quote currency' },
  'move-span': { label: 'From – to', unit: 'time' },
  'trend-filter': { label: 'Trend filter', unit: 'up, flat' },
  'size-limit': { label: 'Size limit', unit: '%' },

  // Road maps, backtests, the app
  'road-map': { label: 'Road map' },
  stage: { label: 'Stage' },
  'road-map-cancel': { label: 'Road map cancelled above / below', unit: 'price' },
  backtest: { label: 'Backtest' },
  won: { label: 'Share won', unit: '%, trades' },
  'average-result': { label: 'Average result', unit: '× risk' },
  'result-per-plan': { label: 'Result per plan', unit: '× risk' },
  'worst-drop': { label: 'Worst drop', unit: '× risk' },
  'time-in-trade': { label: 'Time in trade' },
  'money-result': { label: 'Result in dollars', unit: 'USD' },
  cases: { label: 'cases', unit: 'number' },
  fit: { label: 'Reliability', unit: '%' },
  copilot: { label: 'Copilot' },
} satisfies Record<string, Term>

/** A candle length in words: "On 1 day candles". */
/** What the change of the newest candle is over, beside the phone's price. */
export const changeWords = (timeframe: string, replay = false) =>
  timeframe === '1d'
    ? replay
      ? 'that day'
      : 'today'
    : timeframe === '1w'
      ? replay
        ? 'that week'
        : 'this week'
      : 'this candle'

export const CANDLE_LENGTHS = {
  '15m': '15 minute',
  '1h': '1 hour',
  '4h': '4 hour',
  '1d': '1 day',
  '1w': '1 week',
} as const

export type TermKey = keyof typeof TERMS

export const label = (key: TermKey): string => TERMS[key].label

/** The name on the chart: the short one where there is one. */
export const shortLabel = (key: TermKey): string => {
  const term: Term = TERMS[key]
  return term.short ?? term.label
}

export const unit = (key: TermKey): string | undefined => (TERMS[key] as Term).unit

/** The two names of the term `invalid`: which side of the level ends the count. */
export const invalidLabel = (side: 'below' | 'above') => `Invalid ${side}`

/** "Target 1", "Target 2". */
export const targetLabel = (n: number) => `Target ${n}`

/**
 * The name of a position's level on the chart, with the word that says it is a warning. With two
 * positions open the side takes the place of "Your": "Long stop".
 */
export function positionLabel(
  term: 'your-entry' | 'your-stop' | 'your-take-profit' | 'your-liquidation',
  side?: 'long' | 'short',
  short = false,
): string {
  const name = short ? shortLabel(term) : label(term)
  if (!side) return name
  const what = name.replace(/^Your /, '')
  return `${side === 'long' ? 'Long' : 'Short'} ${what[0]!.toLowerCase()}${what.slice(1)}`
}

/** "Entry", "Long stop": a position's level in the fewest words, for a label with a warning. */
export function leastLabel(term: Parameters<typeof positionLabel>[0], side?: 'long' | 'short') {
  const name = positionLabel(term, side, true).replace(/^Your /, '')
  return `${name[0]!.toUpperCase()}${name.slice(1)}`
}

/**
 * "≈ Plan stop": the name of a plan's level; ≈ for the spot equivalent or an estimate. `short`:
 * "≈ Plan liq.", the one name too long for a phone.
 */
export function planLabel(
  term: 'entry' | 'stop' | 'liquidation' | number,
  about = false,
  short = false,
): string {
  const name =
    typeof term === 'number'
      ? targetLabel(term)
      : short && term === 'liquidation'
        ? 'liq.'
        : label(term)
  return `${about ? '≈ ' : ''}Plan ${name[0]!.toLowerCase()}${name.slice(1)}`
}
