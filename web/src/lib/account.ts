/**
 * The member's Bybit account. Mirrors `backend/src/swellchart/api/account.py` and the enums in
 * `domain.py`: change both together.
 */
import { api } from '@/lib/api'
import type { Side } from '@/lib/sizing'

export type AccountStatus = 'checking' | 'ok' | 'failing' | 'blocked' | 'stopped'

export type AccountReason =
  | 'not_read_only'
  | 'third_party_key'
  | 'can_withdraw'
  | 'ip_not_bound'
  | 'sealing_key_changed'
  | 'key_rejected'
  | 'key_expired'
  | 'ip_mismatch'
  | 'missing_permission'
  | 'not_unified'
  | 'restricted'
  | 'rate_limited'
  | 'unavailable'
  | 'clock'
  | 'unexpected_answer'
  | 'relay_down'

export type MarginMode = 'isolated' | 'cross' | 'portfolio'
export type FillKind = 'trade' | 'adl' | 'liquidation' | 'settlement' | 'block' | 'other'
export type FillSide = 'buy' | 'sell'

/** What the last check found; null: not checked yet. */
export interface KeyChecks {
  read_only: boolean | null
  personal_key: boolean | null
  no_withdraw: boolean | null
  ip_bound: boolean | null
  unified: boolean | null
}

export interface Coin {
  coin: string
  wallet: number | null
  equity: number | null
  usd_value: number | null
  position_im: number | null
  order_im: number | null
}

export interface Connection {
  label: string | null
  status: AccountStatus
  reason: AccountReason | null
  needs_new_key: boolean
  key_saved_at: string
  checked_at: string | null
  checks: KeyChecks
  key_expires_at: string | null
  margin_mode: MarginMode | null
  last_sync_at: string | null
  failing_since: string | null
  /** Not ok, or no complete read for 15 minutes. */
  stale: boolean
  equity: { usd: number; read_at: string; coins: Coin[] } | null
  fees: { maker: number; taker: number; read_at: string } | null
}

export type EquityProblem = 'no_manual_figure' | 'not_connected' | 'not_read' | 'not_positive'

/** The equity and fee that plans are sized with, and both equity figures when known. */
export interface Figures {
  equity_source: 'manual' | 'bybit'
  /** In force; null: see `equity_problem`. */
  equity_usd: number | null
  equity_problem: EquityProblem | null
  /** The problem in words. */
  equity_message: string | null
  manual_equity_usd: number | null
  bybit_equity_usd: number | null
  bybit_equity_read_at: string | null
  bybit_equity_old: boolean
  fee_per_side: number
  fee_source: 'own' | 'account' | 'default'
  fee_read_at: string | null
  fee_old: boolean
}

export interface Account {
  /** Absent from an older API, as is `as_of`. */
  figures?: Figures
  /** The server's time when it answered: ages are measured from it. */
  as_of?: string
  /** The server can take a key. */
  available: boolean
  /** A key has to be bound to all of these. */
  worker_ips: string[]
  connection: Connection | null
}

export interface PositionExit {
  kind: 'stop' | 'take_profit'
  price: number
  /** null: the whole position. */
  qty: number | null
  source: 'position' | 'order'
}

export interface Position {
  symbol: string
  /** The instrument's key, when Swellchart has it. */
  instrument: string | null
  position_idx: number
  side: Side
  qty: number
  entry_price: number
  mark_price: number | null
  liq_price: number | null
  leverage: number | null
  margin: number | null
  settle_coin: string
  auto_add_margin: boolean
  unrealised_pnl: number | null
  stop: number | null
  stop_covers_all: boolean
  take_profit: number | null
  trailing_stop: number | null
  exits: PositionExit[]
  opened_at: string | null
  read_at: string
}

export interface Fill {
  exec_id: string
  order_id: string
  symbol: string
  instrument: string | null
  ts: string
  side: FillSide
  kind: FillKind
  qty: number
  closed_qty: number
  price: number
  fee: number
  fee_coin: string
  maker: boolean
  trade_plan_id: number | null
  /** The member said it belongs to none of their plans. Absent from an older API. */
  no_plan?: boolean
}

export interface FillPage {
  /** Newest first. */
  executions: Fill[]
  /** Pass as `before` for the older ones. */
  next: string | null
}

export interface AccountKeyIn {
  api_key: string
  api_secret: string
  label: string | null
}

export const getAccount = () => api<Account>('/account')
export const putAccountKey = (body: AccountKeyIn) =>
  api<Account>('/account/key', { method: 'PUT', body: JSON.stringify(body) })
export const disconnectAccount = () => api<void>('/account', { method: 'DELETE' })
export const getPositions = () => api<{ positions: Position[] }>('/positions')
export const getFills = (before: string | null) =>
  api<FillPage>(`/executions?limit=50${before ? `&before=${encodeURIComponent(before)}` : ''}`)
