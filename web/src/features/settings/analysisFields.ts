/**
 * The shared analysis settings form (admin). Mirrors SwingSettings, WaveSettings, GapSettings,
 * DataSettings and CopilotSettings in backend/src/swellchart/settings.py, bounds included.
 */
import type { FormPage } from './form/fields'

const SENSITIVITY = /^\d+(\.\d+)?(%|atr)$/

export const ANALYSIS_PAGES: FormPage[] = [
  {
    id: 'swings',
    label: 'Swings',
    groups: [
      {
        fields: [
          { path: 'swings.atr_period', label: 'ATR period', kind: 'integer', unit: 'bars', ge: 2 },
          {
            path: 'swings.atr_multiples',
            label: 'ATR multiples',
            help: 'ZigZag reversal sizes, coarse to fine.',
            kind: 'numberList',
            unit: '× ATR',
            gt: 0,
          },
          {
            path: 'swings.percent_levels',
            label: 'Percent levels',
            help: 'ZigZag reversal sizes on 1d and 1w.',
            kind: 'percentList',
            gt: 0,
            lt: 1,
          },
          {
            path: 'swings.sensitivity',
            label: 'Sensitivity per timeframe',
            help: 'Coarse, medium and fine: a reversal such as 10% or an ATR multiple such as 2.5atr.',
            kind: 'record',
            record: {
              keys: 'timeframes',
              item: 'triple',
              pattern: SENSITIVITY,
              patternHint: 'Use 10% or 2.5atr',
            },
          },
        ],
      },
    ],
  },
  {
    id: 'waves',
    label: 'Waves',
    groups: [
      {
        title: 'Search',
        fields: [
          {
            path: 'waves.instruments',
            label: 'Analysed instruments',
            help: 'The wave engine runs only on these.',
            kind: 'textList',
            instrumentKeys: true,
          },
          {
            path: 'waves.beam_width',
            label: 'Beam width',
            help: 'Partial counts kept at each search step.',
            kind: 'integer',
            ge: 1,
          },
          {
            path: 'waves.stored_per_timeframe',
            label: 'Counts stored per timeframe',
            kind: 'integer',
            ge: 1,
          },
          {
            path: 'waves.shown_per_timeframe',
            label: 'Counts shown per timeframe',
            kind: 'integer',
            ge: 1,
          },
          {
            path: 'waves.max_anchors_per_timeframe',
            label: 'Anchors per timeframe',
            help: 'Starting pivots the search tries.',
            kind: 'integer',
            ge: 1,
          },
          {
            path: 'waves.search_budget_seconds',
            label: 'Search time budget',
            kind: 'number',
            unit: 's',
            gt: 0,
          },
        ],
      },
      {
        title: 'Scoring',
        fields: [
          {
            path: 'waves.soft_invalidation_penalty',
            label: 'Soft invalidation penalty',
            help: 'Subtracted from a count once price closes beyond its soft level.',
            kind: 'number',
            ge: 0,
            le: 1,
            calibrate: true,
          },
          {
            path: 'waves.fib_sigma',
            label: 'Fibonacci σ',
            help: 'How closely ratios must match Fibonacci levels.',
            kind: 'number',
            gt: 0,
            calibrate: true,
          },
          {
            path: 'waves.confidence_temperature',
            label: 'Confidence temperature',
            kind: 'number',
            gt: 0,
            calibrate: true,
          },
          {
            path: 'waves.flat_min_b_retracement',
            label: 'Flat: minimum wave B retracement',
            kind: 'percent',
            ge: 0.5,
            le: 1,
          },
          {
            path: 'waves.running_flat_penalty',
            label: 'Running flat penalty',
            help: 'Subtracted from the score of a flat whose wave C ends short of wave A.',
            kind: 'number',
            ge: 0,
            le: 1,
            calibrate: true,
          },
          {
            path: 'waves.unresolved_subwave_penalty',
            label: 'Unchecked subwaves penalty',
            help: 'Subtracted in proportion to the waves finer pivots could not check.',
            kind: 'number',
            ge: 0,
            le: 1,
            calibrate: true,
          },
          {
            path: 'waves.score_prior_weight',
            label: 'Neutral score weight',
            help: 'Pulls the score of a count with few complete waves toward the middle.',
            kind: 'number',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'waves.guideline_weights',
            label: 'Guideline weights',
            help: 'Set by calibration runs (M7). Empty means equal weights.',
            kind: 'readonly',
            format: (value) =>
              Object.keys((value ?? {}) as object).length === 0 ? 'Equal weights' : 'Calibrated',
          },
        ],
      },
      {
        title: 'Invalidation and targets',
        fields: [
          {
            path: 'waves.invalidation_trigger',
            label: 'Invalidation trigger',
            kind: 'select',
            options: [
              { value: 'trade_through', label: 'Trade through' },
              { value: 'close_beyond', label: 'Close beyond' },
            ],
          },
          {
            path: 'waves.target_cluster_min_pct',
            label: 'Target cluster width, minimum',
            kind: 'percent',
            ge: 0,
          },
          {
            path: 'waves.target_cluster_atr_multiple',
            label: 'Target cluster width, ATR',
            help: 'The wider of the two is used.',
            kind: 'number',
            unit: '× ATR',
            ge: 0,
          },
          {
            path: 'waves.price_scale',
            label: 'Price scale per degree',
            kind: 'record',
            record: {
              keys: 'degrees',
              item: 'select',
              options: [
                { value: 'log', label: 'Log' },
                { value: 'linear', label: 'Linear' },
              ],
            },
          },
        ],
      },
      {
        title: 'Nesting and confluence',
        fields: [
          {
            path: 'waves.degree_weights',
            label: 'Degree weights',
            help: 'Set by calibration runs (M7).',
            kind: 'readonly',
            format: (value) =>
              Object.entries((value ?? {}) as Record<string, number>)
                .map(([degree, weight]) => `${degree} ${weight}`)
                .join(' · '),
          },
          {
            path: 'waves.target_weight_parent',
            label: "Parent's projections",
            help: "Added to a target zone's strength.",
            kind: 'number',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'waves.target_weight_child',
            label: "Child's projections",
            help: "Added to a target zone's strength.",
            kind: 'number',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'waves.confluence_weight_cme_gap',
            label: 'CME gap in a zone',
            help: "Added to a target zone's strength.",
            kind: 'number',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'waves.confluence_weight_fvg',
            label: 'FVG in a zone',
            help: "Added to a target zone's strength.",
            kind: 'number',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'waves.confluence_weight_higher_tf',
            label: 'Higher-timeframe target in a zone',
            help: "Added to a target zone's strength.",
            kind: 'number',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'waves.invalidation_gap_warning_pct',
            label: 'Open gap beyond invalidation',
            help: "Warn when an open gap's fill target lies this close beyond a count's invalidation.",
            kind: 'percent',
            ge: 0,
          },
        ],
      },
    ],
  },
  {
    id: 'gaps',
    label: 'Gaps',
    groups: [
      {
        title: 'CME gaps',
        fields: [
          {
            path: 'gaps.markets',
            label: 'Gap markets',
            help: 'CME roots such as BTC, ES.',
            kind: 'textList',
            upper: true,
          },
          {
            path: 'gaps.min_session_gap_pct',
            label: 'Minimum weekend or holiday gap',
            kind: 'percent',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'gaps.min_maintenance_gap_pct',
            label: 'Minimum maintenance-window gap',
            kind: 'percent',
            ge: 0,
            calibrate: true,
          },
          {
            path: 'gaps.seed_match_tolerance_pct',
            label: 'Seed match tolerance',
            kind: 'percent',
            ge: 0,
          },
        ],
      },
      {
        title: 'Fair value gaps',
        fields: [
          {
            path: 'gaps.min_fvg_atr_multiple',
            label: 'Minimum FVG height',
            kind: 'number',
            unit: '× ATR(14)',
            ge: 0,
          },
          { path: 'gaps.fvg_timeframes', label: 'FVG timeframes', kind: 'timeframeSet' },
          {
            path: 'gaps.fvg_max_age_bars',
            label: 'Hide FVGs older than',
            kind: 'record',
            unit: 'bars',
            record: { keys: 'timeframes', item: 'integer', ge: 1 },
          },
        ],
      },
      {
        title: 'Fill statistics',
        fields: [
          {
            path: 'gaps.size_buckets_pct',
            label: 'Size bucket boundaries',
            help: 'Gap height as a % of its fill target, ascending, for example 0.25, 0.5, 1.',
            kind: 'percentList',
            gt: 0,
            lt: 1,
            minItems: 1,
          },
        ],
      },
    ],
  },
  {
    id: 'data',
    label: 'Data',
    groups: [
      {
        title: 'Instruments and history',
        fields: [
          {
            path: 'data.timeframes',
            label: 'Analysis timeframes',
            kind: 'timeframeSet',
            minItems: 1,
          },
          {
            path: 'data.wave_series_btc',
            label: 'BTC wave series',
            kind: 'instrument',
            watchedOnly: true,
          },
          {
            path: 'data.wave_series_btc_history',
            label: 'BTC history before the wave series',
            kind: 'instrument',
          },
          {
            path: 'data.plan_instrument',
            label: 'Plan instrument',
            help: 'Must be watched: members follow it for plans.',
            kind: 'instrument',
            watchedOnly: true,
          },
          {
            path: 'data.one_minute_days_in_postgres',
            label: '1m bars kept in Postgres',
            help: 'Older 1m history lives in Parquet.',
            kind: 'integer',
            unit: 'days',
            ge: 1,
          },
          {
            path: 'data.archive_after_days',
            label: 'Archive 1m months after',
            help: 'A month of 1m bars is archived to Parquet once it has been over this many days, so late fixes are in first.',
            kind: 'integer',
            unit: 'days',
            ge: 1,
            le: 28,
          },
          {
            path: 'data.archive_backfill_quiet_minutes',
            label: 'Backfill quiet time',
            help: 'The nightly delete of archived 1m bars skips an instrument whose backfill stored a step this recently.',
            kind: 'integer',
            unit: 'min',
            ge: 0,
            le: 1440,
          },
          { path: 'data.backfill_start', label: 'Backfill start', kind: 'date' },
          {
            path: 'data.analysis_lookback_bars',
            label: 'Analysis lookback',
            kind: 'integer',
            unit: 'bars',
            ge: 100,
          },
        ],
      },
      {
        title: 'Live feeds',
        description: 'Applies when the worker restarts.',
        fields: [
          {
            path: 'data.live_overlap_minutes',
            label: 'Live overlap',
            help: 'Each poll re-requests this many stored minutes, so a revised or late minute is stored again.',
            kind: 'integer',
            unit: 'min',
            ge: 0,
            le: 60,
          },
          {
            path: 'data.hole_check_hours',
            label: 'Hole check window',
            help: 'Every 10 minutes the worker re-fetches the missing minutes of this trailing window once.',
            kind: 'integer',
            unit: 'hours',
            ge: 1,
            le: 336,
          },
          {
            path: 'data.dispatch_settle_seconds',
            label: 'Settle time before analysis',
            help: "Wait after a bar closes so the other venue's same minute is in first.",
            kind: 'number',
            unit: 's',
            ge: 0,
            le: 120,
          },
        ],
      },
      {
        title: 'CME futures (Databento)',
        fields: [
          {
            path: 'data.cme_backfill_budget_usd',
            label: 'Backfill budget per run',
            help: 'A CME backfill refuses to start, or stops, above this estimated cost; the command line can raise it for one run.',
            kind: 'number',
            unit: 'USD',
            ge: 0,
          },
          {
            path: 'data.cme_live_monthly_budget_usd',
            label: 'Live polling budget per month',
            help: 'CME polling stops for the rest of the UTC month once its estimated cost reaches this. Applies when the worker restarts.',
            kind: 'number',
            unit: 'USD',
            ge: 0,
          },
          {
            path: 'data.cme_poll_overlap_minutes',
            label: 'CME poll overlap',
            help: 'Each 15-minute poll re-requests this many stored minutes, so late bars and fill-ins at the edge are reconsidered. Applies when the worker restarts.',
            kind: 'integer',
            unit: 'min',
            ge: 0,
            le: 120,
          },
        ],
      },
      {
        title: 'Data quality',
        description: 'Applies when the worker restarts.',
        fields: [
          {
            path: 'data.spike_atr_multiple',
            label: 'Spike threshold',
            kind: 'number',
            unit: '× ATR(14)',
            gt: 0,
          },
          {
            path: 'data.spike_confirm_ratio',
            label: 'Spike confirmation',
            help: "A peer's range must be at least this share of the bar's.",
            kind: 'percent',
            gt: 0,
            le: 1,
          },
          {
            path: 'data.spike_peers',
            label: 'Spike peers',
            kind: 'record',
            record: { keys: 'own', item: 'textList', instrumentKeys: true },
          },
          {
            path: 'data.hole_check_instruments',
            label: 'Hole-checked instruments',
            kind: 'textList',
            instrumentKeys: true,
          },
          {
            path: 'data.stale_after_bars',
            label: 'Stale after',
            kind: 'number',
            unit: 'bars',
            gt: 0,
          },
        ],
      },
    ],
  },
  {
    id: 'copilot',
    label: 'Copilot',
    groups: [
      {
        fields: [
          { path: 'copilot.model', label: 'Model', kind: 'text' },
          {
            path: 'copilot.effort',
            label: 'Effort',
            help: 'How much the model thinks before answering. Higher is slower and costs more.',
            kind: 'select',
            options: [
              { value: 'low', label: 'Low' },
              { value: 'medium', label: 'Medium' },
              { value: 'high', label: 'High' },
              { value: 'xhigh', label: 'Extra high' },
              { value: 'max', label: 'Max' },
            ],
          },
          {
            path: 'copilot.max_candles_per_tool_call',
            label: 'Candles per tool call',
            kind: 'integer',
            unit: 'bars',
            ge: 1,
          },
          {
            path: 'copilot.max_messages_per_user_per_day',
            label: 'Messages per user per day',
            help: 'One shared cap, counted per user.',
            kind: 'integer',
            ge: 0,
          },
        ],
      },
    ],
  },
]
