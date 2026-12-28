/**
 * Personal and shared settings (GET/PUT /settings, /analysis-settings and their /defaults).
 * Mirrors backend/src/swellchart/settings.py; change both together. Shares such as risk per trade
 * are fractions here: 0.01 means 1%.
 */
import { api, ApiError } from '@/lib/api'
import type { Degree } from '@/lib/contract'
import type { CandleTimeframe } from '@/lib/market'

export interface RiskSettings {
  equity_source: 'manual' | 'bybit'
  account_equity_usd: number | null
  risk_per_trade: number
  risk_per_trade_cap: number
  max_leverage: number
  liquidation_safety_multiple: number
  margin_budget_per_trade: number
  stop_buffer_atr_multiple: number
  stop_buffer_min_pct: number
  min_reward_to_risk: number
  min_relative_confidence: number
  max_opposing_confidence: number
  propose_counter_trend: boolean
  plan_expiry_bars: number
  fee_per_side: number
  slippage: number
  margin_mode: 'isolated'
  default_holding_days_for_funding: number
  portfolio_risk_warning: number
}

export interface AlertSettings {
  dedupe_window_minutes: number
  /** ["23:00", "07:00"] in `timezone`, or null for no quiet hours. */
  quiet_hours: [string, string] | null
  timezone: string
  gap_proximity_pct: number
  gap_proximity_rearm_pct: number
  new_plan: boolean
  plan_entry_zone: boolean
  scenario_invalidated_top_n: number
  target_reached: boolean
  gap_filled: boolean
  new_primary_gap: boolean
  gap_proximity: boolean
  minor_gaps: boolean
  daily_brief: boolean
  daily_brief_time: string
  account_sync_failing: boolean
  account_margin_mode: boolean
  position_no_stop: boolean
  position_no_stop_other_symbols: boolean
  position_near_liquidation: boolean
  road_map: boolean
  trend_filter: boolean
  release_heads_up: boolean
  release_heads_up_minutes: number
  news_hack_outage: boolean
  news_etf: boolean
  news_regulation: boolean
  news_macro: boolean
  news_exchange: boolean
  news_per_hour: number
  news_tree: boolean
  price_move: boolean
}

export type ViewName = 'simple' | 'pro'

/** What a member can have been shown once. Kept equal to `SeenKey` in settings.py by a test. */
export const SEEN_KEYS = [
  'tour',
  'view-offer',
  'screen-counts',
  'screen-count',
  'screen-plans',
  'screen-gaps',
  'screen-news',
  'screen-road-maps',
  'screen-backtests',
  'screen-bybit',
  'screen-copilot',
  'pro',
] as const
export type SeenKey = (typeof SEEN_KEYS)[number]

export interface DisplaySettings {
  show_minor_gaps: boolean
  /** Null: not chosen. Absent from older servers. */
  view?: ViewName | null
  /** Absent from older servers. */
  seen?: SeenKey[]
}

export interface UserSettings {
  risk: RiskSettings
  alerts: AlertSettings
  display: DisplaySettings
}

export interface SwingSettings {
  atr_period: number
  atr_multiples: number[]
  percent_levels: number[]
  /** Coarse, medium and fine threshold per timeframe: "10%" or "2.5atr". */
  sensitivity: Partial<Record<CandleTimeframe, [string, string, string]>>
}

export interface WaveSettings {
  /** The instruments the wave engine runs on (#50); absent from older servers. */
  instruments?: string[]
  beam_width: number
  stored_per_timeframe: number
  shown_per_timeframe: number
  max_anchors_per_timeframe: number
  search_budget_seconds: number
  fib_sigma: number
  confidence_temperature: number
  flat_min_b_retracement: number
  /** Absent from older servers; 0 is off. */
  move_on_retrace?: number
  invalidation_trigger: 'trade_through' | 'close_beyond'
  target_cluster_min_pct: number
  target_cluster_atr_multiple: number
  price_scale: Partial<Record<Degree, 'log' | 'linear'>>
  guideline_weights: Record<string, number>
}

export interface GapSettings {
  markets: string[]
  min_session_gap_pct: number
  min_maintenance_gap_pct: number
  min_fvg_atr_multiple: number
  fvg_timeframes: CandleTimeframe[]
  fvg_max_age_bars: Partial<Record<CandleTimeframe, number>>
  seed_match_tolerance_pct: number
  size_buckets_pct: number[]
}

export interface DataSettings {
  timeframes: CandleTimeframe[]
  wave_series_btc: string
  wave_series_btc_history: string
  plan_instrument: string
  one_minute_days_in_postgres: number
  backfill_start: string
  spike_atr_multiple: number
  spike_confirm_ratio: number
  spike_peers: Record<string, string[]>
  hole_check_instruments: string[]
  stale_after_bars: number
  analysis_lookback_bars: number
}

export interface CopilotSettings {
  model: string
  effort: 'low' | 'medium' | 'high' | 'xhigh' | 'max'
  max_candles_per_tool_call: number
  max_messages_per_user_per_day: number
}

export interface TrendFilterSettings {
  base_lookback_days: number
  volatility_days: number
  target_volatility: number
  change_band: number
}

export interface ContextSettings {
  warn_before_minutes: number
  warn_after_minutes: number
  calendar_max_age_days: number
  ratio_source: 'binance' | 'bybit'
  crowded_spread: number
  calm_below: number
  tense_above: number
  /** Absent from older servers. */
  market_cap_enabled?: boolean
}

export interface AnalysisSettings {
  swings: SwingSettings
  waves: WaveSettings
  gaps: GapSettings
  data: DataSettings
  copilot: CopilotSettings
  trend_filter: TrendFilterSettings
  /** Absent from older servers. */
  context?: ContextSettings
}

/** A partial change, e.g. { risk: { max_leverage: 5 } }. */
export type SettingsChange = Record<string, Record<string, unknown>>

/** One entry of FastAPI's 422 list. */
export interface ValidationIssue {
  type: string
  loc: (string | number)[]
  msg: string
}

/** The issues of a 422 from PUT /settings, or null for any other error. */
export function validationIssues(error: unknown): ValidationIssue[] | null {
  if (!(error instanceof ApiError) || error.status !== 422 || !Array.isArray(error.detail))
    return null
  return error.detail.filter(
    (i): i is ValidationIssue =>
      typeof i === 'object' && i !== null && 'loc' in i && Array.isArray(i.loc),
  )
}

const put = <T>(path: string, change: SettingsChange) =>
  api<T>(path, { method: 'PUT', body: JSON.stringify(change) })

export const getUserSettings = () => api<UserSettings>('/settings')
export const getUserDefaults = () => api<UserSettings>('/settings/defaults')
export const putUserSettings = (change: SettingsChange) => put<UserSettings>('/settings', change)
export const getAnalysisSettings = () => api<AnalysisSettings>('/analysis-settings')
export const getAnalysisDefaults = () => api<AnalysisSettings>('/analysis-settings/defaults')
export const putAnalysisSettings = (change: SettingsChange) =>
  put<AnalysisSettings>('/analysis-settings', change)

/** The stored view, or null when none is stored (not chosen, still loading or an older server). */
export const storedView = (settings: UserSettings | undefined): ViewName | null =>
  settings?.display.view ?? null

export const storedSeen = (settings: UserSettings | undefined): SeenKey[] =>
  settings?.display.seen ?? []

/**
 * Saves the view or what was seen. Null when the server refuses it with a 422, as an older one
 * does: the value is then not stored, and the caller keeps its own copy.
 */
export async function putInterfaceSettings(
  change: Pick<DisplaySettings, 'view' | 'seen'>,
): Promise<UserSettings | null> {
  try {
    return await putUserSettings({ display: { ...change } })
  } catch (error) {
    if (validationIssues(error)) return null
    throw error
  }
}
