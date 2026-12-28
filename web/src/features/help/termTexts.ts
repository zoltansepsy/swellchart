/**
 * The explanation of every term (spec: Words and hints). Its own file of the build, loaded when the
 * browser is idle or at the first hint: import it through `loadTermTexts`, never directly.
 */
import type { TermKey } from '@/features/help/terms'

export type TermGroup =
  | 'Price and chart'
  | 'Wave counts'
  | 'Gaps'
  | 'Plans and money'
  | 'Market mood, releases, news and trend'
  | 'Road maps, backtests and the app'

export type Screen =
  | 'chart'
  | 'counts'
  | 'plans'
  | 'gaps'
  | 'news'
  | 'road-maps'
  | 'backtests'
  | 'bybit'
  | 'settings'
  | 'market-cap'

export interface TermText {
  /** At most 140 characters, shown in the card. */
  hint: string
  /** For the help panel. */
  more?: string
  group: TermGroup
  /** The screens that show the term, the one "Show me" goes to first. */
  used: readonly Screen[]
  related?: readonly TermKey[]
}

const EVERYWHERE: readonly Screen[] = [
  'chart',
  'counts',
  'plans',
  'gaps',
  'news',
  'road-maps',
  'backtests',
  'bybit',
  'settings',
  'market-cap',
]

type Row = Omit<TermText, 'group'>

function group<K extends TermKey>(name: TermGroup, rows: Record<K, Row>): Record<K, TermText> {
  const out = {} as Record<K, TermText>
  for (const key in rows) out[key] = { ...rows[key], group: name }
  return out
}

const PRICE_AND_CHART = group('Price and chart', {
  'price-now': {
    hint: 'The last price traded on this market.',
    more: 'It changes all the time while the market is live. If no new price arrives, the app says since when. CME prices reach the app hours late; the app then says how late.',
    used: ['chart'],
    related: ['stale', 'change'],
  },
  change: {
    hint: 'How far price is from the end of the candle before this one.',
    more: 'On the 1 day chart that is the change since 00:00 UTC, or since the last price before a pause of the market. On the 1 hour chart it is the change in this hour.',
    used: ['chart'],
    related: ['price-now', 'candle'],
  },
  candle: {
    hint: 'One bar for one stretch of time: where price started, how high and low it went, and where it ended.',
    more: 'Green: it ended higher than it started. Red: lower. With the colour-blind palette these are blue and orange. A candle in the warning colour holds an unconfirmed spike. The thick part is start to end, the thin lines are the highest and lowest price.',
    used: ['chart', 'settings'],
    related: ['timeframe', 'open', 'high', 'low', 'close'],
  },
  timeframe: {
    hint: 'How much time one candle covers.',
    more: 'Short candles show detail, long candles show the big picture. The app reads each length on its own, so the readings can differ.',
    used: ['chart', 'counts', 'plans', 'gaps', 'backtests', 'settings', 'road-maps'],
    related: ['candle', 'different-ways'],
  },
  open: { hint: 'The first price of this candle.', used: ['chart'], related: ['candle'] },
  high: { hint: 'The highest price of this candle.', used: ['chart'], related: ['candle'] },
  low: { hint: 'The lowest price of this candle.', used: ['chart'], related: ['candle'] },
  close: {
    hint: 'The last price of this candle. For the newest candle: the price now.',
    more: 'The app judges most things by closed candles, because a candle can still change until it ends.',
    used: ['chart'],
    related: ['candle', 'price-now'],
  },
  volume: {
    hint: 'How much was traded in this candle.',
    more: 'A tall bar means many took part. It does not say who was right. On the CME it counts contracts.',
    used: ['chart'],
    related: ['price-spike'],
  },
  'price-spike': {
    hint: 'Price jumped far more than usual here, and no other market confirmed it. The app leaves such prices out of its analysis.',
    used: ['chart'],
    related: ['candle'],
  },
  spot: {
    hint: 'The market where the coin itself is bought and sold.',
    more: 'The wave counts are made on the spot price of Binance.',
    used: ['chart', 'plans', 'gaps'],
    related: ['perpetual', 'price-difference'],
  },
  perpetual: {
    hint: 'A contract that follows the price and never ends. You can trade it with borrowed money.',
    more: 'Its price is close to spot, but not equal. Plans use the Bybit perpetual, because that is where they would be traded.',
    used: ['chart', 'plans', 'bybit'],
    related: ['spot', 'leverage'],
  },
  cme: {
    hint: 'Contracts on the price, traded at the Chicago exchange CME. It pauses at set times, and its chart can have gaps there.',
    more: "Shares, gold and oil contracts still close at weekends and for an hour each day. Bitcoin contracts have traded around the clock since 29 May 2026, with a pause of 2 minutes on weekdays and of 2 hours on Saturday. The app's CME prices arrive hours late, and it says how late.",
    used: ['chart', 'gaps', 'settings'],
    related: ['cme-gap', 'late-data'],
  },
  approx: {
    hint: 'About. This price was converted from another market.',
    more: 'Plans are made in prices of the perpetual, gaps in prices of the CME. On a spot chart both are moved by the present difference between the markets.',
    used: ['chart', 'plans', 'gaps', 'bybit'],
    related: ['price-difference'],
  },
  'price-difference': {
    hint: 'The price of one market minus the price of the other.',
    more: 'Traders call it the basis. It changes, so converted prices are close, not exact.',
    used: ['plans', 'gaps'],
    related: ['approx', 'spot', 'perpetual'],
  },
  rsi: {
    hint: 'Compares recent rises with recent falls, from 0 to 100.',
    more: 'Above 70 many call the market overheated, below 30 oversold. It can stay there for a long time.',
    used: ['chart'],
    related: ['macd'],
  },
  macd: {
    hint: 'Shows whether the short-term trend is faster than the longer one.',
    more: 'Three values: the MACD line, its average (signal line), and the difference between the two (bars).',
    used: ['chart'],
    related: ['rsi'],
  },
  swing: {
    hint: 'A high or low where price turned by enough to count.',
    more: 'The wave counts are built from these points. The newest one can still move.',
    used: ['chart', 'settings'],
    related: ['wave-count'],
  },
  'log-scale': {
    hint: 'Equal distances mean equal percentages.',
    more: 'Useful over many years: a move from 1,000 to 2,000 looks as big as one from 50,000 to 100,000.',
    used: ['chart', 'road-maps', 'settings'],
  },
  layers: {
    hint: 'What is drawn on the chart. Switch each one on or off.',
    more: 'Your own position, with its stop and liquidation, has a switch of its own.',
    used: ['chart'],
    related: ['your-stop', 'your-liquidation'],
  },
  replay: {
    hint: 'Goes back in time and shows the chart as it was then.',
    more: 'The counts shown are those the app had stored at that time.',
    used: ['chart'],
    related: ['count-changes'],
  },
  'four-charts': {
    hint: 'Four candle lengths side by side, with one pointer.',
    used: ['chart'],
    related: ['timeframe'],
  },
  'more-labels': {
    hint: 'Some labels had no room. Press to see all of them as a list.',
    more: 'Zoom in to see them on the chart.',
    used: ['chart'],
  },
  'off-screen': { hint: 'This level is outside the picture, further up or down.', used: ['chart'] },
  stale: {
    hint: 'The source has not sent a new price for longer than normal.',
    more: 'What you see may be old. Check the price at your exchange before you act.',
    used: ['chart', 'plans', 'bybit'],
    related: ['late-data'],
  },
  'late-data': {
    hint: "This market's prices reach the app with a delay.",
    more: 'The app shows them with the time they belong to. Never use them as the price now.',
    used: ['chart', 'gaps'],
    related: ['cme', 'stale'],
  },
  times: {
    hint: 'Clock times are your local time, unless UTC stands beside them. A day on the daily chart starts at 00:00 UTC.',
    used: EVERYWHERE,
  },
  view: {
    hint: 'Simple shows the main points and folds the rest. Pro shows everything at once.',
    more: 'Both show the same numbers. Warnings, your stop and your liquidation are always shown.',
    used: ['settings'],
  },
})

const WAVE_COUNTS = group('Wave counts', {
  'wave-count': {
    hint: 'A way to read the chart: it splits the moves into numbered waves.',
    more: 'The method is called Elliott waves. It says that moves come in fives and corrections in threes. Many readings fit the same chart, so the app ranks several. It is a map, not a forecast.',
    used: ['counts', 'chart', 'settings', 'road-maps', 'plans'],
    related: ['main-count', 'impulse', 'zigzag', 'wave-number'],
  },
  'whole-count': {
    hint: 'Zooms out until the first wave of the count and the newest candle are both on screen.',
    more: 'Older prices are loaded first where needed. A button on the chart brings back the zoom you had. Choosing another count does not move the chart.',
    used: ['chart'],
    related: ['wave-count', 'log-scale'],
  },
  'main-count': {
    hint: 'The reading that the app ranks first.',
    more: 'It can change with every new candle. When it does, the app writes down when and why.',
    used: ['chart', 'counts'],
    related: ['ranking', 'count-changes'],
  },
  impulse: {
    hint: 'A move in five waves: three with the direction, two against it.',
    more: 'Three rules must hold: wave 2 does not go past the start, wave 3 is not the shortest of 1, 3 and 5, wave 4 does not enter the area of wave 1.',
    used: ['counts', 'chart'],
    related: ['diagonal', 'wave-number'],
  },
  zigzag: {
    hint: 'A sharp correction in three waves, named A, B and C.',
    more: 'It moves against the larger trend.',
    used: ['counts', 'chart'],
    related: ['flat', 'impulse'],
  },
  flat: {
    hint: 'A sideways correction in three waves, named A, B and C.',
    more: 'Wave B takes back most of wave A, or more.',
    used: ['counts', 'chart', 'settings'],
    related: ['zigzag'],
  },
  triangle: {
    hint: 'Five swings that get smaller, named A to E.',
    more: 'Often the pause before the last move of a trend.',
    used: ['counts', 'chart', 'plans', 'settings', 'backtests'],
    related: ['setup'],
  },
  diagonal: {
    hint: 'A five-wave move whose waves overlap, like a wedge.',
    more: 'It can stand at the start or at the end of a larger move. The app looks for this pattern only if an admin has switched it on.',
    used: ['counts', 'chart', 'settings'],
    related: ['impulse'],
  },
  combination: {
    hint: 'Two or three corrections in a row.',
    more: 'It mostly moves sideways and takes time. The app looks for this pattern only if an admin has switched it on.',
    used: ['counts', 'chart', 'settings'],
    related: ['zigzag', 'flat'],
  },
  'wave-number': {
    hint: 'The place in the pattern. Numbers go with the move, letters belong to a correction.',
    more: 'Brackets and circles show the size. From large to small: I, ①, (1), 1, i, (i). A hollow label can still move.',
    used: ['chart', 'counts'],
    related: ['degree'],
  },
  degree: {
    hint: 'How large the wave is, from Cycle (years) down to Minuette (hours).',
    more: 'A large wave is made of smaller ones.',
    used: ['counts', 'settings', 'plans'],
    related: ['wave-number', 'count-tree'],
  },
  ranking: {
    hint: 'Compares the counts with each other. It is not the chance that a count comes true.',
    more: 'All counts of one candle length share 100%. The app keeps up to 20 counts, so an average one has about 5%. So 15% means: ranked clearly before the others. It does not mean that it works 15 times out of 100.',
    used: ['chart', 'counts', 'plans', 'road-maps', 'settings', 'backtests'],
    related: ['main-count', 'calibrated', 'score'],
  },
  calibrated: {
    hint: 'How often counts with a similar share of the ranking reached their first target before they became invalid.',
    more: 'It comes from replaying the past, with the number of cases beside it. Some figures count past plans instead: target before stop. The past need not repeat. Few cases mean little.',
    used: ['counts', 'plans', 'road-maps', 'backtests'],
    related: ['cases', 'ranking', 'fit'],
  },
  invalid: {
    hint: 'If price goes past this level, the count is wrong and the app drops it.',
    more: 'For some counts touching the level is enough, or a candle must close past it: the count’s details say which. The app then marks the count Invalidated or Superseded. It is not a stop. Your own stop is a separate line. A count can also lose its rank before it is invalid.',
    used: ['chart', 'counts', 'plans', 'settings', 'backtests'],
    related: ['stop', 'count-status'],
  },
  target: {
    hint: 'A price area where this wave could end, if the count is right.',
    more: 'It comes from the length of earlier waves. Price can turn before it or run past it.',
    used: ['chart', 'counts', 'plans', 'road-maps', 'backtests', 'settings'],
    related: ['target-basis', 'target-strength', 'target-passed'],
  },
  'target-passed': {
    hint: 'Already reached: price has been at this target.',
    more: 'The count may still be open, but this target is behind it. A reached target does not make a count wrong; only its invalid level does.',
    used: ['chart', 'counts'],
    related: ['target'],
  },
  'last-changed': {
    hint: 'The count is checked at every candle close. This is when it last changed.',
    used: ['counts'],
    related: ['count-changes'],
  },
  'target-basis': {
    hint: 'The length of an earlier wave times a usual ratio, for example 1.618.',
    more: 'These ratios (0.382, 0.618, 1, 1.618, 2.618) come from the Fibonacci numbers. Traders watch them. They are habits, not laws.',
    used: ['counts', 'plans'],
    related: ['target'],
  },
  'target-strength': {
    hint: 'How much meets in this area, as a weighted sum of its reasons. The higher, the more.',
    used: ['counts'],
    related: ['target'],
  },
  score: {
    hint: 'How well the count fits the usual shape of such a pattern, from 0 to 1.',
    more: 'It measures the fit to the rules, not success.',
    used: ['counts', 'backtests'],
    related: ['ranking'],
  },
  'different-ways': {
    hint: 'The main counts of two candle lengths expect different next moves.',
    more: 'A small move against a larger one is normal, and the app does not report it. This message means the two counts do not fit together, so they cannot both be right.',
    used: ['chart', 'counts', 'plans'],
    related: ['next-move', 'timeframe'],
  },
  'next-move': {
    hint: 'The direction the main count expects next on this candle length.',
    used: ['chart', 'counts'],
    related: ['main-count'],
  },
  'count-status': {
    hint: 'Target hit: reached, which does not make a count wrong; only its invalid level does. Active, Candidate: rank. Completed: waves done.',
    more: 'Invalidated: price went past the invalid level. Superseded: price went past the level too, but an earlier wave may only have become longer. The app then looks for a new count.',
    used: ['counts'],
    related: ['invalid', 'count-changes'],
  },
  'count-tree': {
    hint: 'How this count fits into the longer candles, and what it looks like in the shorter ones.',
    used: ['counts'],
    related: ['degree', 'timeframe'],
  },
  'count-changes': {
    hint: 'Every change with its time: rank, level, targets, status.',
    more: 'The app keeps the record, also when it was wrong.',
    used: ['counts'],
    related: ['replay'],
  },
})

const GAPS = group('Gaps', {
  'cme-gap': {
    hint: 'The CME paused and went on at another price. The area in between was skipped.',
    more: 'Some traders expect price to come back and fill it. It does not have to. "How often they fill" shows what happened to earlier gaps.',
    used: ['gaps', 'chart', 'counts', 'settings', 'road-maps'],
    related: ['filled', 'fill-rate', 'cme'],
  },
  'fair-value-gap': {
    hint: 'Price moved so fast that three candles left an area between them.',
    more: 'Traders watch such areas as possible places to pause. They can appear on any market; the app marks them on Bitcoin only.',
    used: ['gaps', 'chart', 'counts', 'settings'],
    related: ['cme-gap'],
  },
  'fills-at': {
    hint: 'The gap is closed when price reaches this level.',
    more: 'On a spot chart the CME price is converted, so it is approximate.',
    used: ['gaps'],
    related: ['filled', 'approx'],
  },
  filled: {
    hint: 'How much of the gap price has already covered.',
    more: '0% means open, 100% means closed.',
    used: ['gaps', 'chart'],
    related: ['fills-at'],
  },
  away: {
    hint: 'How far price has to move to reach this level.',
    more: '↑ means the level is above the price, ↓ below.',
    used: ['gaps', 'chart', 'counts'],
    related: ['price-now'],
  },
  'gap-age': { hint: 'Time since the gap appeared.', used: ['gaps'] },
  'gap-kind': {
    hint: 'The pause in which it appeared: weekend or holiday, the Saturday pause, or the short daily one.',
    more: 'Weekend and holiday gaps are the ones most traders mean. Bitcoin has had no new ones since 29 May 2026, because it now trades at weekends too.',
    used: ['gaps'],
    related: ['cme-gap', 'minor-gap'],
  },
  'minor-gap': {
    hint: 'A gap from a short daily pause. It is hidden until you switch minor gaps on.',
    more: 'Kept for the statistics. It alerts you only if you switch that on in Settings.',
    used: ['gaps', 'settings'],
    related: ['gap-kind'],
  },
  'fill-rate': {
    hint: 'Of all earlier gaps of this kind, the share that was closed within that time.',
    more: 'Gaps that are still open are counted fairly: as "not yet", for as long as they have existed. The number of gaps stands beside it.',
    used: ['gaps'],
    related: ['cme-gap', 'cases'],
  },
  'furthest-away': {
    hint: 'How far price moved away before it came back, or so far if the gap is still open.',
    more: 'Shows how far price went the other way in the meantime.',
    used: ['gaps'],
    related: ['filled'],
  },
})

const PLANS_AND_MONEY = group('Plans and money', {
  plan: {
    hint: 'An example of how a count could be traded: entry, stop, targets and size.',
    more: 'The app never places orders. A plan is a calculation from your settings. Whether you use it is your decision.',
    used: ['plans', 'chart', 'settings', 'backtests'],
    related: ['setup', 'entry', 'stop', 'size'],
  },
  'plan-status': {
    hint: 'Proposed: waits for its entry. Armed: entry reached. Taken: you are in it. Closed: over. Expired or dismissed: no longer offered.',
    more: 'You dismiss a plan yourself. A plan expires when its reason has aged, for example when its count changes.',
    used: ['plans'],
    related: ['expires', 'entry'],
  },
  setup: {
    hint: 'The place in the wave count from which the plan starts, for example wave 3 after wave 2.',
    used: ['plans', 'backtests'],
    related: ['plan', 'wave-number'],
  },
  'long-short': {
    hint: 'Long earns when price rises, short earns when price falls.',
    more: 'Without a stop, either can lose all the money set aside for the trade. With cross margin, or when margin is added automatically, it can lose more of your account.',
    used: ['plans', 'chart', 'bybit', 'backtests'],
    related: ['stop'],
  },
  entry: {
    hint: 'The price at which the trade would start.',
    more: 'A limit order waits at this price. A stop order starts the trade when price breaks the level.',
    used: ['plans', 'chart', 'settings', 'backtests'],
    related: ['stop', 'your-entry'],
  },
  stop: {
    hint: 'The price at which the loss is taken. The size is set so that you lose the planned amount there.',
    more: 'In a fast market the real price can be worse than the stop.',
    used: ['plans', 'chart', 'settings', 'backtests'],
    related: ['planned-risk', 'liquidation', 'your-stop', 'invalid'],
  },
  liquidation: {
    hint: 'The price at which the exchange closes the trade and keeps the margin.',
    more: 'It must be further away than the stop. Every plan is checked for that. The figure is an estimate; the exchange shows the exact one.',
    used: ['plans', 'chart', 'bybit', 'settings'],
    related: ['leverage', 'stop', 'your-liquidation'],
  },
  leverage: {
    hint: 'How many times larger the position is than the money set aside for it.',
    more: 'More leverage brings the liquidation closer. It does not change the planned risk, because the size is set by the stop.',
    used: ['plans', 'bybit', 'settings'],
    related: ['margin', 'liquidation'],
  },
  'mark-price': {
    hint: 'The price Bybit uses for your open result and your liquidation. It can differ from the last traded price.',
    used: ['bybit'],
    related: ['your-liquidation', 'unrealised'],
  },
  unrealised: {
    hint: 'What the open position has gained or lost at the mark price, before fees. It changes until you close it.',
    used: ['bybit', 'chart'],
    related: ['mark-price'],
  },
  margin: {
    hint: 'The money the exchange sets aside for this trade.',
    used: ['plans', 'bybit', 'settings'],
    related: ['isolated-margin', 'leverage'],
  },
  'isolated-margin': {
    hint: 'Only the money set aside for this trade can be lost.',
    more: 'With cross margin the whole account backs the trade, so a loss can take more. Plans assume isolated margin.',
    used: ['plans', 'bybit', 'chart', 'settings'],
    related: ['margin', 'auto-add-margin'],
  },
  'auto-add-margin': {
    hint: 'Bybit adds money from your balance when the trade goes against you.',
    more: 'This moves the liquidation away, but it puts more of your money at risk.',
    used: ['bybit', 'plans', 'chart'],
    related: ['isolated-margin'],
  },
  size: {
    hint: 'How much to buy or sell so that the stop costs the planned risk.',
    used: ['plans'],
    related: ['planned-risk', 'position-value', 'your-size'],
  },
  'position-value': {
    hint: 'Size times price.',
    more: 'Traders call it notional. With leverage it is larger than your own money in the trade.',
    used: ['plans'],
    related: ['size', 'leverage'],
  },
  'planned-risk': {
    hint: 'What you lose if the stop is hit, with fees and slippage. Funding is not included.',
    more: 'You set the share of your account in Settings › Risk.',
    used: ['plans', 'settings'],
    related: ['at-risk', 'size', 'fees'],
  },
  'at-risk': {
    hint: 'What your open position loses if its stop is hit.',
    more: 'Any part without a stop is counted up to the liquidation. With cross margin or auto-add margin there is no fixed limit, and the app says so.',
    used: ['plans', 'chart', 'bybit'],
    related: ['planned-risk', 'your-stop'],
  },
  'reward-to-risk': {
    hint: 'How much target 1 brings for each dollar at risk, after fees and slippage. Funding is not included.',
    more: '"2.0 to 1" means: two dollars to win for one to lose. It does not say how often it works.',
    used: ['plans', 'settings'],
    related: ['r', 'target'],
  },
  r: {
    hint: 'A result measured in planned risks. 2 times the risk on a $100 risk is $200.',
    more: 'It makes trades of different size comparable. Traders write 2R.',
    used: ['backtests', 'plans'],
    related: ['planned-risk', 'reward-to-risk'],
  },
  ruler: {
    hint: 'The levels of the plan in true proportion.',
    more: 'Look at two distances: entry to stop, and stop to liquidation. If the second one is small, the leverage is high. The sign ⫽ means a part was left out.',
    used: ['plans'],
    related: ['stop', 'liquidation'],
  },
  funding: {
    hint: 'A payment between long and short traders, usually every eight hours.',
    more: 'It can cost or earn. The plan estimates it for the expected holding time.',
    used: ['plans', 'settings'],
    related: ['perpetual', 'fees'],
  },
  fees: {
    hint: 'What the exchange takes, and the small loss from a worse price.',
    more: 'Both are already part of the planned risk.',
    used: ['plans', 'settings', 'bybit', 'backtests'],
    related: ['planned-risk'],
  },
  equity: {
    hint: 'The money in your account, open results included.',
    more: 'You type it in, or it comes from Bybit. Plans are sized from it.',
    used: ['settings', 'plans', 'bybit', 'backtests'],
    related: ['size', 'planned-risk'],
  },
  'portfolio-guard': {
    hint: 'Adds up the risk of your armed and taken plans and your open positions, and warns above your limit.',
    more: 'A position matched with a plan is counted once.',
    used: ['plans', 'settings'],
    related: ['at-risk', 'plan-status'],
  },
  'against-trend': {
    hint: 'The next longer candles point the other way.',
    more: 'Such trades go against the stronger side. Many traders leave them out or trade them smaller.',
    used: ['plans', 'settings'],
    related: ['different-ways'],
  },
  expires: {
    hint: 'After this time the plan is no longer offered, because the reason for it has aged.',
    used: ['plans', 'settings'],
    related: ['plan-status'],
  },
  'your-size': {
    hint: 'How much your open position holds, read from Bybit.',
    used: ['bybit', 'chart', 'plans'],
    related: ['size', 'your-entry'],
  },
  'your-position': {
    hint: 'Your open position at Bybit: entry, stop, take profits and liquidation.',
    used: ['bybit', 'chart'],
    related: ['your-stop', 'your-liquidation'],
  },
  'your-entry': {
    hint: 'The average price of your open position, read from Bybit.',
    used: ['bybit', 'chart', 'plans'],
    related: ['entry'],
  },
  'your-stop': {
    hint: 'The stop order that is really at Bybit now.',
    more: "It can differ from the plan's stop. The app can read it, not change it.",
    used: ['bybit', 'chart', 'plans'],
    related: ['stop', 'at-risk'],
  },
  'your-take-profit': {
    hint: 'Your order at Bybit that closes the trade, or part of it, in profit.',
    used: ['bybit', 'chart'],
    related: ['target'],
  },
  'your-liquidation': {
    hint: 'The price at which Bybit would close your position.',
    more: 'With cross margin it moves with your whole account, so it is an estimate.',
    used: ['bybit', 'chart', 'plans'],
    related: ['liquidation', 'isolated-margin'],
  },
})

const CONTEXT = group('Market mood, releases, news and trend', {
  'market-cap': {
    hint: 'What all coins are worth together, as one source counts it. Samples, not traded prices.',
    more: 'Without Bitcoin takes Bitcoin’s share out of the total. The source can be wrong: a sample whose total jumps while Bitcoin and ether stand still is left out.',
    used: ['market-cap', 'chart'],
  },
  'market-mood': {
    hint: 'Two readings of how other traders are placed. Context, not a signal.',
    more: 'They can stay at the edge for weeks.',
    used: ['chart'],
    related: ['long-to-short', 'expected-swings'],
  },
  'long-to-short': {
    hint: 'Accounts that bet on a rise for each one that bets on a fall.',
    more: 'It counts accounts, not money: one large trader counts as much as a small one. "Crowded" means far from the usual of the last weeks.',
    used: ['chart'],
    related: ['market-mood', 'reading-curve'],
  },
  'expected-swings': {
    hint: "How large the option market expects Bitcoin's moves of the next 30 days to be, written as a yearly figure.",
    more: 'Traders call it implied volatility. It says how much, not which way. "Tense" means clearly above its own recent average.',
    used: ['chart'],
    related: ['market-mood', 'reading-curve'],
  },
  'reading-curve': {
    hint: 'The last 30 days of this reading. The dashed line is its average.',
    used: ['chart'],
  },
  release: {
    hint: 'A planned publication that can move all markets within seconds.',
    more: 'The app marks three: the inflation figures (CPI), the jobs report and the decisions of the US central bank (Fed).',
    used: ['chart', 'plans', 'settings'],
    related: ['cpi', 'jobs', 'fed'],
  },
  cpi: {
    hint: 'Monthly figure for consumer prices in the US.',
    used: ['chart', 'settings'],
    related: ['release'],
  },
  jobs: {
    hint: 'Monthly figure for new jobs in the US.',
    used: ['chart', 'settings'],
    related: ['release'],
  },
  fed: {
    hint: 'The US central bank says where it sets its interest rate.',
    used: ['chart', 'settings'],
    related: ['release'],
  },
  'news-mark': {
    hint: 'Headlines the app received at this time. The number says how many.',
    more: 'A headline beside a move does not prove that it caused the move. Press to read them.',
    used: ['news', 'chart', 'settings'],
    related: ['received'],
  },
  received: {
    hint: 'When the app first saw the headline.',
    more: 'This time is never changed later. "Published" is the time the source gives.',
    used: ['news'],
    related: ['news-mark'],
  },
  post: {
    hint: 'Something an account wrote on X or Truth Social. Anyone can be wrong: it is context, not a fact.',
    used: ['news'],
    related: ['fast-news'],
  },
  'not-live': {
    hint: 'The app did not see this as it came out, so it may be much older than when it arrived.',
    used: ['news'],
    related: ['received'],
  },
  'fast-news': {
    hint: 'A news source, Tree News, that delivers within seconds. While it is broken, headlines may be missing.',
    used: ['news'],
    related: ['post'],
  },
  'sudden-move': {
    hint: 'A Bitcoin price change far larger than usual for that hour. It says nothing about what comes next.',
    more: 'At least 1.2% within 5 minutes or 2% within 15, and at least six times the usual. A second market must have moved the same way, at least half as far.',
    used: ['news', 'chart'],
    related: ['usual-move'],
  },
  'usual-move': {
    hint: 'The middle size of a move over this many minutes, around this hour, in the last four weeks.',
    more: 'Weekdays and weekends are counted apart.',
    used: ['news'],
    related: ['sudden-move'],
  },
  'price-after': {
    hint: 'The price when the app found the move. It may have gone on since.',
    used: ['news'],
    related: ['sudden-move'],
  },
  'move-span': {
    hint: 'When the move began and where it stood when the app found it, in your local time.',
    used: ['news'],
    related: ['sudden-move'],
  },
  'trend-filter': {
    hint: 'Says whether Bitcoin is above its closes of earlier weeks and months. It is meant to limit losses, not to find trades.',
    more: 'Once a day it compares the last close with four earlier ones. When most are lower, the trend is up. It does not change your counts or plans.',
    used: ['chart', 'plans', 'settings'],
    related: ['size-limit'],
  },
  'size-limit': {
    hint: 'The largest long position this filter would allow, as a share of your account without leverage.',
    more: 'It gets smaller when price swings a lot.',
    used: ['chart', 'plans', 'settings'],
    related: ['trend-filter'],
  },
})

const APP = group('Road maps, backtests and the app', {
  'road-map': {
    hint: 'Your own idea of the next months, in stages. The app follows it and tells you what happens.',
    more: "It is your view, not the app's. The app checks your levels. Where you typed no cancel level, it can take one from the stage before.",
    used: ['road-maps', 'chart', 'settings'],
    related: ['stage', 'road-map-cancel'],
  },
  stage: {
    hint: 'One step of your road map: a direction and a price area.',
    used: ['road-maps', 'chart', 'settings'],
    related: ['road-map'],
  },
  'road-map-cancel': {
    hint: 'If price goes past this level, your idea no longer holds.',
    more: 'A level you typed wins. Without one, the app can take it from the stage before.',
    used: ['road-maps', 'chart'],
    related: ['road-map'],
  },
  backtest: {
    hint: "Replays past years and counts what the app's plans would have done.",
    more: 'Past results do not say what comes next. The whole position leaves at target 1; fees are included.',
    used: ['backtests'],
    related: ['won', 'average-result', 'worst-drop'],
  },
  won: {
    hint: 'Of all closed trades, the share that reached target 1 before the stop.',
    more: 'After costs such a trade can, rarely, still end with a small loss. Alone the share says little: read it with the average result.',
    used: ['backtests'],
    related: ['average-result', 'cases'],
  },
  'average-result': {
    hint: 'What one closed trade brought on average, in times the risk.',
    more: 'Above 0 it earned, below 0 it lost.',
    used: ['backtests'],
    related: ['r', 'won'],
  },
  'result-per-plan': {
    hint: 'What one plan brought on average, in times the risk. Plans that never filled count as 0.',
    more: 'Plans still open, or with an unknown result, are left out.',
    used: ['backtests'],
    related: ['average-result', 'r'],
  },
  'worst-drop': {
    hint: 'The deepest fall of the running total from a high.',
    more: 'Ask yourself whether you would have kept going.',
    used: ['backtests'],
    related: ['r'],
  },
  'time-in-trade': {
    hint: 'How long a trade was open, from entry to exit.',
    more: 'The median is the middle one: half of the trades were shorter, half longer.',
    used: ['backtests'],
  },
  'money-result': {
    hint: 'What the closed trades would have made or lost on the account size you gave, after costs.',
    more: 'Every trade is sized from the same starting amount: gains are not reinvested. Trades that ran at the same time are all counted, even if one account could not have held them all.',
    used: ['backtests'],
  },
  cases: {
    hint: 'How many trades or counts a figure rests on.',
    more: 'Below 30 the backtest report writes "few": such a figure can be luck.',
    used: ['backtests', 'counts', 'gaps', 'plans', 'road-maps'],
    related: ['calibrated', 'won'],
  },
  fit: {
    hint: 'Compares the share of the ranking with how often such counts or plans reached their first target.',
    more: 'On the diagonal line both are equal.',
    used: ['backtests'],
    related: ['calibrated', 'score'],
  },
  copilot: {
    hint: 'Answers questions about what the app shows, in plain words.',
    more: "It uses only the app's own data and checks its numbers against it. It can still be wrong.",
    used: EVERYWHERE,
  },
})

export const TERM_TEXTS: Record<TermKey, TermText> = {
  ...PRICE_AND_CHART,
  ...WAVE_COUNTS,
  ...GAPS,
  ...PLANS_AND_MONEY,
  ...CONTEXT,
  ...APP,
}
