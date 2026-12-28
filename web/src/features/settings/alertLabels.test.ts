import { describe, expect, it } from 'vitest'

import type { AlertItem, AlertType } from '@/lib/telegram'
import { alertStatusText, alertTypeLabel } from './alertLabels'

const now = new Date(2026, 11, 22, 15, 0)

const item = (changes: Partial<AlertItem>): AlertItem => ({
  id: 1,
  type: 'test',
  status: 'pending',
  reason: null,
  paused: false,
  summary: 's',
  link: null,
  created_at: new Date(2026, 11, 22, 14, 0).toISOString(),
  deliver_after: new Date(2026, 11, 22, 14, 0).toISOString(),
  sent_at: null,
  ...changes,
})

describe('alert labels', () => {
  it('names every type', () => {
    const types: AlertType[] = [
      'new_plan',
      'plan_entry_zone',
      'scenario_invalidated',
      'target_reached',
      'gap_filled',
      'new_gap',
      'gap_proximity',
      'feed_stale',
      'feed_recovered',
      'test',
      'daily_brief',
      'road_map_zone',
      'road_map_stage_done',
      'road_map_cancelled',
      'trend_filter',
      'release_heads_up',
      'news',
      'price_move',
    ]
    for (const type of types) expect(alertTypeLabel(type)).toBeTruthy()
  })

  it.each<[AlertType, string]>([
    ['account_key', 'Bybit key refused'],
    ['account_key_expiry', 'Bybit key expiring'],
    ['account_sync_failing', 'Bybit sync failing'],
    ['account_margin_mode', 'Margin mode'],
    ['position_no_stop', 'Position without a stop'],
    ['position_near_liquidation', 'Near liquidation'],
  ])('names %s and says why it was dropped', (type, label) => {
    expect(alertTypeLabel(type)).toBe(label)
    expect(alertStatusText(item({ type, status: 'expired', reason: 'outdated' }), now)).toBe(
      'Dropped: no longer true',
    )
  })

  it.each<[Partial<AlertItem>, string]>([
    [{ status: 'sent', sent_at: new Date(2026, 11, 22, 14, 5).toISOString() }, 'Sent 14:05'],
    [{ status: 'sending' }, 'Sending'],
    [{ status: 'pending' }, 'Sending'],
    [
      { reason: 'quiet_hours', deliver_after: new Date(2026, 11, 22, 16, 0).toISOString() },
      'Held until 16:00 (quiet hours)',
    ],
    [{ reason: 'quiet_hours' }, 'Sending'],
    [{ deliver_after: new Date(2026, 11, 22, 16, 0).toISOString() }, 'Waiting until 16:00'],
    [{ paused: true }, 'Paused: a data feed is stale'],
    [{ reason: 'retry' }, 'Retrying'],
    [
      { status: 'suppressed', reason: 'duplicate' },
      'Not sent: same alert within your repeat window',
    ],
    [
      { type: 'feed_recovered', status: 'suppressed', reason: 'duplicate' },
      'Not sent: you were not told the feed was stale',
    ],
    [{ status: 'failed', reason: 'chat_blocked' }, 'Not delivered: chat blocked'],
    [{ status: 'failed', reason: 'not_linked' }, 'Not delivered: no linked chat'],
    [{ status: 'failed', reason: 'rejected' }, 'Not delivered'],
    [{ status: 'failed', reason: 'too_many_attempts' }, 'Not delivered'],
    [{ status: 'expired', reason: 'feed_stale' }, 'Dropped: the data feed stayed stale'],
    [{ status: 'expired', reason: 'outdated' }, 'Dropped: the feed changed again'],
    [{ status: 'expired', reason: 'too_old' }, 'Dropped: not sent within 24 hours'],
    [{ type: 'news', status: 'expired', reason: 'too_old' }, 'Dropped: not sent within 10 minutes'],
    [
      { type: 'price_move', status: 'expired', reason: 'too_old' },
      'Dropped: not sent within 10 minutes',
    ],
  ])('%o reads %s', (changes, text) => {
    expect(alertStatusText(item(changes), now)).toBe(text)
  })
})
