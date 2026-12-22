import type { QueryClient } from '@tanstack/react-query'

import type { Me } from '@/features/auth/me'
import { settingsKeys } from '@/features/settings/queries'
import { telegramKeys } from '@/features/settings/telegramQueries'
import type { AnalysisSettings, UserSettings } from '@/lib/settings'
import type { AlertItem, TelegramStatus } from '@/lib/telegram'
import { queryKeys } from '@/lib/queryKeys'
import type { AdminInstrument, Watchlist } from '@/lib/watchlist'
import defaultsJson from '@/test/settings-defaults.json'
import { instruments, member } from '@/test/fixtures'

export const admin: Me = {
  user_id: 'admin-1',
  email: 'owner@example.com',
  display_name: 'Owner',
  role: 'admin',
  must_change_password: false,
}

export const trader: Me = member

/** The code's defaults, kept equal to the backend's by a backend test. */
export const userDefaults = defaultsJson.user as unknown as UserSettings
export const analysisDefaults = defaultsJson.analysis as unknown as AnalysisSettings

/** A user who has set their equity and a few values of their own. */
export const userSettings: UserSettings = {
  ...userDefaults,
  risk: { ...userDefaults.risk, account_equity_usd: 25000, max_leverage: 5 },
  alerts: {
    ...userDefaults.alerts,
    timezone: 'Europe/Budapest',
    quiet_hours: ['23:00', '07:00'],
  },
}

export const analysisSettings: AnalysisSettings = {
  ...analysisDefaults,
  waves: { ...analysisDefaults.waves, beam_width: 150 },
}

export const members: Me[] = [
  admin,
  {
    user_id: 'trader-2',
    email: 'friend@example.com',
    display_name: 'Friend',
    role: 'trader',
    must_change_password: false,
  },
  {
    user_id: 'trader-3',
    email: 'new@example.com',
    display_name: null,
    role: 'trader',
    must_change_password: true,
  },
]

const UNWATCHED = ['BTCUSD@bitstamp-spot', 'MBT@cme-continuous']
const REQUIRED: Record<string, string[]> = {
  'BTCUSDT@binance-spot': ['data.wave_series_btc'],
  'BTCUSDT@bybit-perp': ['data.plan_instrument'],
}

/** Every instrument as an admin sees it: Bitstamp and MBT unwatched, two required by settings. */
export const adminInstruments: AdminInstrument[] = instruments.map((i) => ({
  key: i.key,
  symbol: i.symbol,
  venue: i.venue,
  kind: i.kind,
  tick_size: i.tick_size,
  multiplier: i.multiplier,
  watched: !UNWATCHED.includes(i.key),
  required_by: REQUIRED[i.key] ?? [],
}))

/** The seven watched instruments, as GET /instruments returns them. */
export const watchedInstruments = instruments.filter((i) => !UNWATCHED.includes(i.key))

export const watchlist: Watchlist = {
  instruments: ['BTCUSDT@bybit-perp', 'ES@cme-continuous'],
}

export const telegramNotLinked: TelegramStatus = { bot_username: 'SwellchartBot', link: null }

export const telegramLinked: TelegramStatus = {
  bot_username: 'SwellchartBot',
  link: { chat_label: '@friend', linked_at: '2026-12-21T09:00:00Z', blocked: false },
}

export const telegramBlocked: TelegramStatus = {
  ...telegramLinked,
  link: { ...telegramLinked.link!, blocked: true },
}

const alert = (id: number, changes: Partial<AlertItem>): AlertItem => ({
  id,
  type: 'gap_filled',
  status: 'sent',
  reason: null,
  paused: false,
  summary: 'Gap filled · BTC · CME continuous',
  link: `${window.location.origin}/gaps?gap=${id}`,
  created_at: '2026-12-21T13:05:00Z',
  deliver_after: '2026-12-21T13:05:00Z',
  sent_at: null,
  ...changes,
})

/** One alert in every state Recent alerts can show. */
export const recentAlerts: AlertItem[] = [
  alert(1, { sent_at: '2026-12-21T13:05:02Z' }),
  alert(2, {
    type: 'new_plan',
    summary: 'New plan · BTCUSDT · Bybit perp · 4h · Long',
    status: 'pending',
    reason: 'quiet_hours',
    deliver_after: '2026-12-21T16:00:00Z',
  }),
  alert(3, {
    type: 'gap_proximity',
    summary: 'Near a CME gap · BTC · CME continuous',
    status: 'pending',
    paused: true,
  }),
  alert(4, {
    type: 'target_reached',
    summary: 'Target reached · BTCUSDT · Binance spot · 4h',
    status: 'pending',
    reason: 'retry',
  }),
  alert(5, {
    type: 'plan_entry_zone',
    summary: 'Entry reached · BTCUSDT · Bybit perp · 4h · Long',
    status: 'sending',
  }),
  alert(6, {
    type: 'new_gap',
    summary: 'New CME gap · BTC · CME continuous',
    status: 'suppressed',
    reason: 'duplicate',
  }),
  alert(7, {
    type: 'scenario_invalidated',
    summary: 'Count invalidated · BTCUSDT · Binance spot · 1d',
    status: 'failed',
    reason: 'chat_blocked',
  }),
  alert(8, {
    type: 'test',
    summary: 'Test alert',
    status: 'failed',
    reason: 'not_linked',
    link: null,
  }),
  alert(9, {
    type: 'feed_stale',
    summary: 'Feed stale · BTCUSDT · Bybit perp',
    status: 'failed',
    reason: 'rejected',
  }),
  alert(10, {
    type: 'feed_recovered',
    summary: 'Feed live again · BTCUSDT · Bybit perp',
    status: 'expired',
    reason: 'feed_stale',
  }),
]

interface SeedOptions {
  role?: Me['role']
  user?: UserSettings
  analysis?: AnalysisSettings
  follows?: Watchlist
}

/** Every query the Settings screen reads, for a member of the given role. */
export function seedSettings(
  client: QueryClient,
  {
    role = 'trader',
    user = userSettings,
    analysis = analysisSettings,
    follows = watchlist,
  }: SeedOptions = {},
) {
  client.setQueryData(queryKeys.me, role === 'admin' ? admin : trader)
  client.setQueryData(queryKeys.instruments, watchedInstruments)
  client.setQueryData(settingsKeys.mine, user)
  client.setQueryData(settingsKeys.mineDefaults, userDefaults)
  client.setQueryData(queryKeys.watchlist, follows)
  client.setQueryData(telegramKeys.status, telegramNotLinked)
  client.setQueryData(telegramKeys.recent, { alerts: [] })
  if (role === 'admin') {
    client.setQueryData(settingsKeys.analysis, analysis)
    client.setQueryData(settingsKeys.analysisDefaults, analysisDefaults)
    client.setQueryData(settingsKeys.allInstruments, adminInstruments)
    client.setQueryData(queryKeys.members, members)
  }
}
