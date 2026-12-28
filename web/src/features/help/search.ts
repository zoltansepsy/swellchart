/** What the help panel and the palette find a word by. Pure, and no part of the entry script. */
import { label, TERMS, type TermKey } from '@/features/help/terms'
import type { Screen, TermText } from '@/features/help/termTexts'

type Texts = Record<TermKey, TermText>

/** Names in a list where the term's own label cannot stand alone. */
const NAMES: Partial<Record<TermKey, string>> = {
  approx: '≈ (about)',
  change: 'Price change',
  'different-ways': 'Two candle lengths point different ways',
}

export function termName(key: TermKey): string {
  const name = NAMES[key] ?? label(key)
  return name.charAt(0).toUpperCase() + name.slice(1)
}

/** Terms of things the app does not show yet: the Simple and Pro views (pull request 9). */
export const HIDDEN: readonly TermKey[] = ['view']

export const KEYS = (Object.keys(TERMS) as TermKey[]).filter((key) => !HIDDEN.includes(key))

/** Old names of the app and the words traders use. Never shown: only searched. */
export const ALIASES: Partial<Record<TermKey, readonly string[]>> = {
  change: ['change'],
  timeframe: ['timeframe', 'interval'],
  volume: ['Vol'],
  perpetual: ['perp', 'perps', 'futures'],
  approx: ['about', 'approximately'],
  'price-difference': ['basis', 'premium'],
  swing: ['pivot', 'pivots'],
  layers: ['overlays'],
  candle: ['color', 'colour'],
  plan: ['plan'],
  'wave-count': ['scenario', 'Elliott wave'],
  'main-count': ['leading count', 'top count'],
  ranking: ['confidence', 'likelihood', 'relative likelihood', 'probability'],
  calibrated: ['calibration', 'hit rate'],
  invalid: ['Inv', 'invalidation'],
  target: ['T1', 'T2', 'T3', 'TP1', 'TP2', 'TP3', 'price target'],
  'different-ways': ['conflict'],
  'cme-gap': ['gap', 'weekend gap'],
  'fair-value-gap': ['FVG', 'imbalance'],
  'long-short': ['long', 'short'],
  stop: ['SL', 'stop loss'],
  liquidation: ['Liq'],
  'isolated-margin': ['cross margin'],
  'position-value': ['notional'],
  'planned-risk': ['risk amount'],
  'reward-to-risk': ['R:R', 'RR', 'risk reward', 'risk/reward'],
  r: ['R', '2R', 'R multiple'],
  funding: ['funding rate'],
  equity: ['balance', 'account size'],
  'against-trend': ['counter-trend'],
  unrealised: ['unrealized', 'PnL', 'P&L', 'P/L', 'profit and loss'],
  'your-entry': ['Bybit entry'],
  'your-stop': ['Bybit stop'],
  'your-take-profit': ['TP', 'Bybit TP'],
  'your-liquidation': ['Liq', 'Bybit liq'],
  'market-mood': ['context', 'sentiment'],
  'long-to-short': ['long short ratio'],
  'expected-swings': ['implied volatility', 'IV', 'DVOL'],
  'trend-filter': ['regime'],
  won: ['win rate', 'winrate', 'hit rate'],
  'average-result': ['expectancy', 'average R'],
  'result-per-plan': ['expectancy'],
  'worst-drop': ['drawdown', 'max drawdown'],
  cases: ['n', 'sample size'],
  fit: ['calibration'],
  copilot: ['AI', 'assistant'],
}

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** A hyphen, a slash, a colon and a space are the same to a search. */
const plain = (text: string) =>
  text
    .toLowerCase()
    .replace(/[-/:\s]+/g, ' ')
    .trim()

const namesOf = (key: TermKey) => [termName(key), ...(ALIASES[key] ?? [])].map(plain)

/** One letter wrong, missing or too many, at most. */
function oneOff(a: string, b: string): boolean {
  if (Math.abs(a.length - b.length) > 1) return false
  let i = 0
  while (i < a.length && a[i] === b[i]) i++
  const rest = (s: string, skip: number) => s.slice(i + skip)
  return rest(a, 1) === rest(b, 1) || rest(a, 1) === rest(b, 0) || rest(a, 0) === rest(b, 1)
}

/**
 * The terms that answer a search, best first: the word itself (or without its plural "s"), then
 * the beginning of a name, then a word inside it, then the explanations. Two letters or fewer only
 * match a name from its start. Where nothing matches, one typing error is allowed in longer names.
 */
export function searchTerms(query: string, texts?: Texts): TermKey[] {
  const q = plain(query)
  if (q === '') return []
  const one = q.length > 2 && q.endsWith('s') ? q.slice(0, -1) : q
  const word = new RegExp(`(^|[^a-z0-9])${escape(q)}`)
  const rank = (key: TermKey): number => {
    const names = namesOf(key)
    if (names.includes(q)) return 0
    if (names.includes(one)) return 1
    if (names.some((n) => n.startsWith(q))) return 2
    if (names.some((n) => n.startsWith(one))) return 3
    if (q.length < 3) return 9
    if (names.some((n) => word.test(n))) return 4
    if (names.some((n) => n.includes(q))) return 5
    const text = texts?.[key]
    return text && (word.test(plain(text.hint)) || word.test(plain(text.more ?? ''))) ? 6 : 9
  }
  const found = KEYS.map((key) => [rank(key), key] as const)
    .filter(([r]) => r < 9)
    .sort((a, b) => a[0] - b[0])
    .map(([, key]) => key)
  if (found.length > 0) return found
  return KEYS.filter((key) =>
    namesOf(key)
      .flatMap((name) => [name, ...name.split(' ')])
      .some((name) => name.length >= 5 && oneOff(q, name)),
  )
}

/** Patterns the app looks for only when an admin switched them on: there may be nothing to show. */
export const NOT_SHOWN: readonly TermKey[] = ['diagonal', 'combination']

const PATHS: [string, Screen][] = [
  ['/chart', 'chart'],
  ['/scenarios', 'counts'],
  ['/plans', 'plans'],
  ['/gaps', 'gaps'],
  ['/news', 'news'],
  ['/road-maps', 'road-maps'],
  ['/backtests', 'backtests'],
  ['/account', 'bybit'],
  ['/settings', 'settings'],
  ['/market-cap', 'market-cap'],
]

export const screenOf = (pathname: string): Screen =>
  PATHS.find(([path]) => pathname.startsWith(path))?.[1] ?? 'chart'

/** Each screen: its name, its way in, and what to expect there when a word is not to be seen. */
export const SCREEN_INFO: Record<Screen, { name: string; path: string; expect: string }> = {
  chart: {
    name: 'Chart',
    path: '/chart',
    expect:
      'Some words appear only when there is something to show, such as a release or a position of yours.',
  },
  counts: {
    name: 'Wave counts',
    path: '/scenarios',
    expect: 'A market without wave counts shows none. Some words stand in a count’s details.',
  },
  plans: {
    name: 'Plans',
    path: '/plans',
    expect: 'Often there is no plan. The screen then says why, and the word may not be on it.',
  },
  gaps: {
    name: 'Gaps',
    path: '/gaps',
    expect: 'With no open or matching gap, the word may not be on it.',
  },
  news: {
    name: 'News',
    path: '/news',
    expect:
      'Headlines can appear some minutes after they come out; how soon depends on the source.',
  },
  'road-maps': {
    name: 'Road maps',
    path: '/road-maps',
    expect: 'Without a road map of your own there is little to see: make one first.',
  },
  backtests: {
    name: 'Backtests',
    path: '/backtests',
    expect: 'Figures appear once a test has run.',
  },
  bybit: {
    name: 'Bybit account',
    path: '/account',
    expect: 'It has figures only once you connect a read-only key in Settings.',
  },
  settings: {
    name: 'Settings',
    path: '/settings',
    expect: 'The word may be in one of its sections.',
  },
  'market-cap': {
    name: 'Total crypto market cap',
    path: '/market-cap',
    expect: 'It draws the figure once samples have been stored.',
  },
}

/** The words a newcomer meets first on each screen, shown with their hint. */
export const FIRST: Record<Screen, readonly TermKey[]> = {
  chart: ['candle', 'main-count', 'invalid', 'target', 'ranking', 'cme-gap', 'trend-filter'],
  counts: ['wave-count', 'main-count', 'ranking', 'invalid', 'target', 'wave-number', 'degree'],
  plans: ['plan', 'entry', 'stop', 'planned-risk', 'reward-to-risk', 'liquidation', 'leverage'],
  gaps: ['cme-gap', 'fills-at', 'filled', 'away', 'fair-value-gap', 'fill-rate'],
  news: ['news-mark', 'received'],
  'road-maps': ['road-map', 'stage', 'road-map-cancel', 'target'],
  backtests: ['backtest', 'won', 'average-result', 'worst-drop', 'r', 'cases'],
  bybit: ['your-entry', 'your-stop', 'your-liquidation', 'mark-price', 'unrealised', 'at-risk'],
  settings: ['equity', 'planned-risk', 'leverage', 'liquidation', 'reward-to-risk', 'ranking'],
  'market-cap': ['market-cap'],
}

/** The words of a screen: the first ones, then the rest. */
export function onScreen(screen: Screen, texts: Texts): { first: TermKey[]; rest: TermKey[] } {
  const first = FIRST[screen].filter((key) => texts[key].used.includes(screen))
  const rest = KEYS.filter((key) => !first.includes(key) && texts[key].used.includes(screen))
  return { first, rest }
}

/** Where "Show me" goes: the screen open now if it uses the word, else the word's main screen. */
export function showScreen(used: readonly Screen[], here: Screen): Screen {
  return used.includes(here) ? here : used[0]!
}
