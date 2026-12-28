/**
 * The personal settings forms. Mirrors RiskSettings, AlertSettings and DisplaySettings in
 * backend/src/swellchart/settings.py (bounds included); a test fails when a setting has no field.
 */
import type { FieldSpec, FormPage } from './form/fields'
import { clean } from './form/units'
import { likelihoodHint } from './likelihoodHint'

/** When the likelihood limits are looked at again (docs/decisions.md). */
const REVISIT_LIMIT = 'Revisit once 30 plans have closed on both sides'

const NEWS_TOPICS = ['hack_outage', 'etf', 'regulation', 'macro', 'exchange']
const aNewsTopicOn = (get: (path: string) => unknown) =>
  NEWS_TOPICS.some((topic) => get(`alerts.news_${topic}`) === true)

export const RISK_PAGE: FormPage = {
  id: 'risk',
  label: 'Risk and sizing',
  groups: [
    {
      title: 'Equity',
      fields: [
        {
          path: 'risk.equity_source',
          label: 'Equity source',
          help: 'Which equity sizes new plans.',
          kind: 'select',
          options: [
            { value: 'manual', label: 'My own figure' },
            { value: 'bybit', label: 'Bybit account' },
          ],
        },
        {
          path: 'risk.account_equity_usd',
          label: 'Account equity',
          help: 'Your own figure. Plans need one of the two.',
          kind: 'number',
          unit: 'USD',
          nullable: true,
          grouping: true,
          gt: 0,
          hint: (get) => {
            if (get('risk.equity_source') === 'bybit') {
              return 'Not used while the source is your Bybit account.'
            }
            const equity = get('risk.account_equity_usd')
            const risk = get('risk.risk_per_trade')
            if (typeof equity !== 'number' || typeof risk !== 'number') return null
            const usd = (equity * risk).toLocaleString('en-US', { maximumFractionDigits: 2 })
            return `= ${usd} USD per plan at ${clean(risk * 100)}%`
          },
        },
      ],
    },
    {
      title: 'Risk per plan',
      fields: [
        {
          path: 'risk.risk_per_trade',
          label: 'Risk per trade',
          help: 'Share of equity a plan loses if its stop is hit, fees and slippage included.',
          kind: 'percent',
          gt: 0,
          maxFrom: 'risk.risk_per_trade_cap',
        },
        {
          path: 'risk.risk_per_trade_cap',
          label: 'Risk cap',
          help: "Your own ceiling. Never more than 2%: Swellchart's hard cap.",
          kind: 'percent',
          gt: 0,
          le: 0.02,
        },
        {
          path: 'risk.portfolio_risk_warning',
          label: 'Portfolio risk warning',
          help: 'Warn when the risk of armed and taken plans and open positions together exceeds this.',
          kind: 'percent',
          gt: 0,
        },
      ],
    },
    {
      title: 'Leverage and margin',
      fields: [
        {
          path: 'risk.max_leverage',
          label: 'Max leverage',
          help: 'Sizing never uses more. Bybit allows up to 150× on BTCUSDT.',
          kind: 'number',
          unit: '×',
          ge: 1,
          le: 1000,
        },
        {
          path: 'risk.margin_budget_per_trade',
          label: 'Margin budget per trade',
          help: 'Most of your equity one plan may tie up as margin.',
          kind: 'percent',
          gt: 0,
          le: 1,
        },
        {
          path: 'risk.liquidation_safety_multiple',
          label: 'Liquidation safety',
          help: 'Liquidation must be at least this many stop distances from entry.',
          kind: 'number',
          unit: '× stop distance',
          ge: 1,
        },
        {
          path: 'risk.margin_mode',
          label: 'Margin mode',
          help: 'Isolated. Plans assume isolated margin.',
          kind: 'readonly',
          format: () => 'Isolated',
        },
      ],
    },
    {
      title: 'Stop and funding',
      fields: [
        {
          path: 'risk.stop_buffer_atr_multiple',
          label: 'Stop buffer',
          help: 'The stop sits beyond the invalidation price by the larger of this and the minimum below.',
          kind: 'number',
          unit: '× ATR(14)',
          ge: 0,
        },
        {
          path: 'risk.stop_buffer_min_pct',
          label: 'Stop buffer, minimum',
          help: 'Of the invalidation price.',
          kind: 'percent',
          ge: 0,
        },
        {
          path: 'risk.default_holding_days_for_funding',
          label: 'Holding time for funding',
          help: 'Used when a wave count has no time projection.',
          kind: 'number',
          unit: 'days',
          gt: 0,
        },
      ],
    },
  ],
}

export const FILTERS_PAGE: FormPage = {
  id: 'filters',
  label: 'Plan filters',
  groups: [
    {
      fields: [
        {
          path: 'risk.min_reward_to_risk',
          label: 'Lowest reward to risk',
          help: 'What target 1 must bring for each dollar at risk, after fees and slippage.',
          kind: 'number',
          unit: 'to 1',
          gt: 0,
        },
        {
          path: 'risk.min_relative_confidence',
          label: 'Lowest share of the ranking',
          help: 'A count needs this share to get a plan. Up to 20 counts on a candle length share 100%, so an average one has 5%. A higher minimum means fewer plans, and nothing shows that they are better: from 2018 to 2024, counts with a higher value did not reach their target more often.',
          kind: 'percent',
          ge: 0,
          le: 1,
          calibrate: REVISIT_LIMIT,
          hint: (get) => likelihoodHint(get('risk.min_relative_confidence')),
        },
        {
          path: 'risk.max_opposing_confidence',
          label: 'Opposing share limit',
          help: 'How much of the ranking on the next longer candles may point against a plan. 50% means: no plan when more than half of it points the other way.',
          kind: 'percent',
          ge: 0,
          le: 1,
          calibrate: REVISIT_LIMIT,
        },
        {
          path: 'risk.propose_counter_trend',
          label: 'Counter-trend plans',
          help: 'Also propose plans above that limit, labelled counter-trend.',
          kind: 'toggle',
        },
        {
          path: 'risk.plan_expiry_bars',
          label: 'Plan expiry',
          help: 'A plan not yet taken expires after this many candles of its length.',
          kind: 'integer',
          unit: 'candles',
          ge: 1,
          le: 1000,
        },
      ],
    },
  ],
}

export const FEES_PAGE: FormPage = {
  id: 'fees',
  label: 'Fees and slippage',
  groups: [
    {
      fields: [
        {
          path: 'risk.fee_per_side',
          label: 'Fee per side',
          help: 'Used on both sides. At the default value, a connected Bybit account’s own taker rate is used instead.',
          kind: 'percent',
          ge: 0,
        },
        {
          path: 'risk.slippage',
          label: 'Slippage',
          help: 'The worse price assumed when the stop is filled at market.',
          kind: 'percent',
          ge: 0,
        },
      ],
    },
  ],
}

export const ALERTS_PAGE: FormPage = {
  id: 'alerts',
  label: 'Alerts',
  groups: [
    {
      title: 'What to alert',
      fields: [
        {
          path: 'alerts.new_plan',
          label: 'New trade plan',
          help: 'A message when the app proposes a plan for you.',
          kind: 'toggle',
        },
        {
          path: 'alerts.plan_entry_zone',
          label: "Price enters a plan's entry zone",
          help: "A message when price reaches the area where a plan's trade would start.",
          kind: 'toggle',
        },
        {
          path: 'alerts.scenario_invalidated_top_n',
          label: 'Wave count invalid',
          help: 'For the counts ranked this high on each candle length. 0 turns it off.',
          kind: 'integer',
          unit: 'top counts',
          ge: 0,
        },
        {
          path: 'alerts.target_reached',
          label: 'Target zone reached',
          help: 'A message when price reaches a target area of one of the top counts.',
          kind: 'toggle',
        },
        {
          path: 'alerts.gap_filled',
          label: 'CME gap partly or fully filled',
          help: 'When price enters or fills a CME gap. Gaps from the daily pause also need Minor gaps.',
          kind: 'toggle',
        },
        {
          path: 'alerts.new_primary_gap',
          label: 'New CME gap',
          help: 'A gap from a weekend, a holiday or the Saturday pause. Gaps from the daily pause also need Minor gaps.',
          kind: 'toggle',
        },
        {
          path: 'alerts.minor_gaps',
          label: 'Minor gaps',
          help: "Also tell me about gaps from the CME's short daily pause.",
          kind: 'toggle',
        },
      ],
    },
    {
      title: 'Gap proximity',
      fields: [
        {
          path: 'alerts.gap_proximity',
          label: 'Price near an open Bitcoin CME gap',
          help: 'A message when price comes close to it. Gaps from the daily pause are left out.',
          kind: 'toggle',
        },
        {
          path: 'alerts.gap_proximity_pct',
          label: 'Near means within',
          help: 'How close price must be to the price that fills the gap, in percent of the current price.',
          kind: 'percent',
          ge: 0,
          enabledWhen: (get) => get('alerts.gap_proximity') === true,
        },
        {
          path: 'alerts.gap_proximity_rearm_pct',
          label: 'Tell me again after moving away',
          help: 'For the same gap, the next message comes only after price has been this far from that price.',
          kind: 'percent',
          ge: 0,
          enabledWhen: (get) => get('alerts.gap_proximity') === true,
        },
      ],
    },
    {
      title: 'Road maps',
      fields: [
        {
          path: 'alerts.road_map',
          label: 'Road map events',
          help: 'When price reaches a stage’s zone, a stage is done or a road map is cancelled. Changes you make by hand are not sent.',
          kind: 'toggle',
        },
      ],
    },
    {
      title: 'Trend filter',
      fields: [
        {
          path: 'alerts.trend_filter',
          label: 'Size limit changes',
          help: 'When the trend filter turns flat, turns up or changes its size limit. At most once a day.',
          kind: 'toggle',
        },
      ],
    },
    {
      title: 'US releases',
      fields: [
        {
          path: 'alerts.release_heads_up',
          label: 'Before a release',
          help: 'A message before each Fed statement, CPI and US jobs report. None in quiet hours. Context, not a signal.',
          kind: 'toggle',
        },
        {
          path: 'alerts.release_heads_up_minutes',
          label: 'Minutes before',
          help: 'How long before a release the message is sent.',
          kind: 'integer',
          unit: 'min',
          ge: 5,
          le: 1440,
          enabledWhen: (get) => get('alerts.release_heads_up') === true,
        },
      ],
    },
    {
      title: 'Sudden moves',
      description:
        'At most one message an hour (a move twice as large may break this once) and five a day (UTC). None in quiet hours. Context, not a signal.',
      fields: [
        {
          path: 'alerts.price_move',
          label: 'Sudden moves of Bitcoin',
          help: 'A message when Bitcoin moves at least 1.2% in 5 minutes or 2% in 15, far more than usual for the hour, with the headlines published around it. Sent also if you follow no market.',
          kind: 'toggle',
        },
      ],
    },
    {
      title: 'News',
      description: 'Headlines as they arrive. None in quiet hours. Context, not a signal.',
      fields: [
        {
          path: 'alerts.news_hack_outage',
          label: 'Hacks and outages',
          help: 'A message for a headline about a hack or an outage.',
          kind: 'toggle',
        },
        {
          path: 'alerts.news_etf',
          label: 'ETFs',
          help: 'A message for a headline about exchange-traded funds (ETFs).',
          kind: 'toggle',
        },
        {
          path: 'alerts.news_regulation',
          label: 'Regulation',
          help: 'A message for a headline about laws and regulators.',
          kind: 'toggle',
        },
        {
          path: 'alerts.news_macro',
          label: 'US macro',
          help: 'A message for a headline about the US economy and its central bank.',
          kind: 'toggle',
        },
        {
          path: 'alerts.news_exchange',
          label: 'Exchanges',
          help: 'A message for a headline about crypto exchanges.',
          kind: 'toggle',
        },
        {
          path: 'alerts.news_tree',
          label: 'Fast news in news alerts',
          help: 'Also send headlines of the fast source, Tree News, posts included, on the topics switched on above.',
          kind: 'toggle',
          enabledWhen: aNewsTopicOn,
        },
        {
          path: 'alerts.news_per_hour',
          label: 'At most per hour',
          unit: 'messages',
          help: 'No more headline messages than this within one hour.',
          kind: 'integer',
          ge: 1,
          le: 20,
          enabledWhen: aNewsTopicOn,
        },
      ],
    },
    {
      title: 'Bybit account',
      description:
        'For your connected Bybit account. You are always told when Bybit refuses your key and before it expires.',
      fields: [
        {
          path: 'alerts.position_near_liquidation',
          label: 'Position near liquidation',
          help: 'Within 5% of the liquidation price. Sent in quiet hours too.',
          kind: 'toggle',
        },
        {
          path: 'alerts.position_no_stop',
          label: 'Position without a stop',
          help: 'On the market your plans are made for.',
          kind: 'toggle',
        },
        {
          path: 'alerts.position_no_stop_other_symbols',
          label: 'Also on other markets',
          help: 'Also for positions on markets your plans are not made for.',
          kind: 'toggle',
          enabledWhen: (get) => get('alerts.position_no_stop') === true,
        },
        {
          path: 'alerts.account_margin_mode',
          label: 'Margin mode is not isolated',
          help: 'Plans assume isolated margin.',
          kind: 'toggle',
        },
        {
          path: 'alerts.account_sync_failing',
          label: 'Sync failing',
          help: 'When your account could not be read for 15 minutes. Position alerts pause until it works again.',
          kind: 'toggle',
        },
      ],
    },
    {
      title: 'Delivery',
      fields: [
        {
          path: 'alerts.timezone',
          label: 'Time zone',
          help: 'Quiet hours and the daily brief use it.',
          kind: 'timezone',
        },
        {
          path: 'alerts.quiet_hours',
          label: 'Quiet hours',
          help: 'No alerts between these times, except feed and worker health, a refused Bybit key and a position near liquidation. Spans midnight when From is later than Until.',
          kind: 'timeRange',
        },
        {
          path: 'alerts.dedupe_window_minutes',
          label: 'Repeat window',
          help: 'Identical alerts within this window are sent once.',
          kind: 'integer',
          unit: 'min',
          ge: 0,
        },
      ],
    },
    {
      title: 'Daily brief',
      fields: [
        {
          path: 'alerts.daily_brief',
          label: 'Daily brief',
          help: 'Once a day by Telegram: top counts, what changed, CME gaps filled, your armed plans, US releases and headlines. Needs a linked chat.',
          kind: 'toggle',
        },
        {
          path: 'alerts.daily_brief_time',
          label: 'Brief time',
          help: 'In your time zone. A time inside quiet hours moves to when they end.',
          kind: 'time',
          enabledWhen: (get) => get('alerts.daily_brief') === true,
        },
      ],
    },
  ],
}

/** Off until the two views exist (#132, pull request 9). */
export const SHOW_VIEW_SETTING: boolean = false

export const VIEW_FIELD: FieldSpec = {
  path: 'display.view',
  label: 'View',
  help: 'Simple shows the main points and folds the rest. Pro shows everything at once.',
  kind: 'select',
  nullable: true,
  options: [
    { value: 'simple', label: 'Simple' },
    { value: 'pro', label: 'Pro' },
  ],
  // An older server has no such setting and would refuse it.
  enabledWhen: (get) => get('display.view') !== undefined,
}

export const DISPLAY_PAGE: FormPage = {
  id: 'display',
  label: 'Display',
  groups: [
    {
      title: 'Chart',
      fields: [
        {
          path: 'display.show_minor_gaps',
          label: 'Show minor gaps on the chart',
          help: "Draws the gaps of the CME's short daily pause too.",
          kind: 'toggle',
        },
      ],
    },
    ...(SHOW_VIEW_SETTING ? [{ title: 'View', fields: [VIEW_FIELD] }] : []),
  ],
}

export const PERSONAL_PAGES: FormPage[] = [
  RISK_PAGE,
  FILTERS_PAGE,
  FEES_PAGE,
  ALERTS_PAGE,
  DISPLAY_PAGE,
]
