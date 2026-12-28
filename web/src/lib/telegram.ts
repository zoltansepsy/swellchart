import { api } from '@/lib/api'

/** Mirrors `backend/src/swellchart/api/telegram.py` and the enums in `domain.py`: change both
 * together. */

export type AlertType =
  | 'new_plan'
  | 'plan_entry_zone'
  | 'scenario_invalidated'
  | 'target_reached'
  | 'gap_filled'
  | 'new_gap'
  | 'gap_proximity'
  | 'feed_stale'
  | 'feed_recovered'
  | 'test'
  | 'daily_brief'
  | 'account_key'
  | 'account_key_expiry'
  | 'account_sync_failing'
  | 'account_margin_mode'
  | 'position_no_stop'
  | 'position_near_liquidation'
  | 'road_map_zone'
  | 'road_map_stage_done'
  | 'road_map_cancelled'
  | 'trend_filter'
  | 'release_heads_up'
  | 'news'
  | 'price_move'

export type AlertStatus = 'pending' | 'sending' | 'sent' | 'suppressed' | 'failed' | 'expired'

export type AlertReason =
  | 'quiet_hours'
  | 'retry'
  | 'duplicate'
  | 'chat_blocked'
  | 'not_linked'
  | 'rejected'
  | 'too_many_attempts'
  | 'feed_stale'
  | 'outdated'
  | 'too_old'

export interface TelegramLink {
  chat_label: string
  linked_at: string
  blocked: boolean
}

export interface TelegramStatus {
  /** Null while the worker has no bot token. */
  bot_username: string | null
  link: TelegramLink | null
}

export interface LinkCode {
  code: string
  expires_at: string
  deep_link: string
  command: string
}

export interface AlertItem {
  id: number
  type: AlertType
  status: AlertStatus
  reason: AlertReason | null
  paused: boolean
  summary: string
  link: string | null
  created_at: string
  deliver_after: string
  sent_at: string | null
}

export const getTelegram = () => api<TelegramStatus>('/telegram')
export const createLinkCode = () => api<LinkCode>('/telegram/link-code', { method: 'POST' })
export const unlinkTelegram = () => api<void>('/telegram', { method: 'DELETE' })
export const sendTestAlert = () => api<{ alert_id: number }>('/telegram/test', { method: 'POST' })
export const getRecentAlerts = (limit = 20) =>
  api<{ alerts: AlertItem[] }>(`/alerts?limit=${limit}`)
