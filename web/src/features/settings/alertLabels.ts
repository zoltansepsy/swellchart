import { formatClock } from '@/lib/format'
import type { AlertItem, AlertType } from '@/lib/telegram'

const TYPES: Record<AlertType, string> = {
  new_plan: 'New plan',
  plan_entry_zone: 'Entry reached',
  scenario_invalidated: 'Wave count invalid',
  target_reached: 'Target reached',
  gap_filled: 'Gap filled',
  new_gap: 'New gap',
  gap_proximity: 'Gap nearby',
  feed_stale: 'Prices are not arriving',
  feed_recovered: 'Prices arrive again',
  test: 'Test',
  daily_brief: 'Daily brief',
  account_key: 'Bybit key refused',
  account_key_expiry: 'Bybit key expiring',
  account_sync_failing: 'Bybit sync failing',
  account_margin_mode: 'Margin mode',
  position_no_stop: 'Position without a stop',
  position_near_liquidation: 'Near liquidation',
  road_map_zone: 'Road map zone reached',
  road_map_stage_done: 'Road map stage done',
  road_map_cancelled: 'Road map cancelled',
  trend_filter: 'Trend filter',
  release_heads_up: 'Release soon',
  news: 'News',
  price_move: 'Sudden move',
}

/** Dropped as outdated, these stopped being true; for the others, the feed changed again. */
const ACCOUNT_TYPES: ReadonlySet<AlertType> = new Set<AlertType>([
  'account_key',
  'account_key_expiry',
  'account_sync_failing',
  'account_margin_mode',
  'position_no_stop',
  'position_near_liquidation',
])

/** Of use only just after what they tell of. */
const SHORT_LIVED: ReadonlySet<AlertType> = new Set<AlertType>(['news', 'price_move'])

// A type this version of the app does not know yet still shows as a notification.
export const alertTypeLabel = (type: AlertType): string => TYPES[type] ?? 'Notification'

/** What happened to an alert, in words. */
export function alertStatusText(item: AlertItem, now: Date): string {
  switch (item.status) {
    case 'sent':
      return `Sent ${formatClock(item.sent_at ?? item.created_at, now)}`
    case 'sending':
      return 'Sending'
    case 'pending':
      if (item.reason === 'quiet_hours' && new Date(item.deliver_after) > now)
        return `Held until ${formatClock(item.deliver_after, now)} (quiet hours)`
      if (item.paused) return 'Paused: a data feed is stale'
      if (item.reason === 'retry') return 'Retrying'
      if (new Date(item.deliver_after) > now)
        return `Waiting until ${formatClock(item.deliver_after, now)}`
      return 'Sending'
    case 'suppressed':
      // "Live again" is only sent to someone who was told "stale".
      if (item.type === 'feed_recovered') return 'Not sent: you were not told the feed was stale'
      return 'Not sent: same alert within your repeat window'
    case 'failed':
      if (item.reason === 'chat_blocked') return 'Not delivered: chat blocked'
      if (item.reason === 'not_linked') return 'Not delivered: no linked chat'
      return 'Not delivered'
    case 'expired':
      if (item.reason === 'outdated')
        return ACCOUNT_TYPES.has(item.type)
          ? 'Dropped: no longer true'
          : 'Dropped: the feed changed again'
      if (item.reason === 'too_old')
        return `Dropped: not sent within ${SHORT_LIVED.has(item.type) ? '10 minutes' : '24 hours'}`
      return 'Dropped: the data feed stayed stale'
  }
}
