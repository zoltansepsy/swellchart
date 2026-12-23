import { formatClock } from '@/lib/format'
import type { AlertItem, AlertType } from '@/lib/telegram'

const TYPES: Record<AlertType, string> = {
  new_plan: 'New plan',
  plan_entry_zone: 'Entry reached',
  scenario_invalidated: 'Count invalidated',
  target_reached: 'Target reached',
  gap_filled: 'Gap filled',
  new_gap: 'New gap',
  gap_proximity: 'Gap nearby',
  feed_stale: 'Feed stale',
  feed_recovered: 'Feed recovered',
  test: 'Test',
  daily_brief: 'Daily brief',
}

export const alertTypeLabel = (type: AlertType): string => TYPES[type]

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
      if (item.reason === 'outdated') return 'Dropped: the feed changed again'
      if (item.reason === 'too_old') return 'Dropped: not sent within 24 hours'
      return 'Dropped: the data feed stayed stale'
  }
}
