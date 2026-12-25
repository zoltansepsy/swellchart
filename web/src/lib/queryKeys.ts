/**
 * Root of every server-state query key. Feature hooks extend a root, e.g. ['gaps', { instrument,
 * status }]. Live events invalidate by root (features/live/events.ts), so a query outside these
 * roots never refreshes live.
 */
export const queryKeys = {
  me: ['me'],
  instruments: ['instruments'],
  candles: ['candles'],
  scenarios: ['scenarios'],
  analysis: ['analysis'],
  gaps: ['gaps'],
  plans: ['plans'],
  alerts: ['alerts'],
  settings: ['settings'],
  watchlist: ['watchlist'],
  members: ['members'],
  pivots: ['pivots'],
  copilot: ['copilot'],
  backtests: ['backtests'],
  calibration: ['calibration'],
  account: ['account'],
  matches: ['matches'],
  roadMaps: ['road-maps'],
  trendFilter: ['trend-filter'],
  releases: ['releases'],
  marketContext: ['market-context'],
  news: ['news'],
} as const
