/**
 * Made-up Bybit accounts for stories and tests. Addresses are from 203.0.113.0/24 (reserved for
 * documentation). Times are relative to now, which stories and screenshots hold still.
 */
import type { QueryClient } from '@tanstack/react-query'

import { accountKeys } from '@/features/account/queries'
import type { Account, Connection, Figures, Fill, FillPage, Position } from '@/lib/account'

const MINUTE = 60_000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

export const ago = (ms: number) => new Date(Date.now() - ms).toISOString()
export const ahead = (ms: number) => new Date(Date.now() + ms).toISOString()

export const WORKER_IPS = ['203.0.113.10']

export const notConnected: Account = {
  available: true,
  worker_ips: WORKER_IPS,
  connection: null,
}
export const notSetUp: Account = { available: false, worker_ips: [], connection: null }
export const noAddress: Account = { available: true, worker_ips: [], connection: null }

export function connection(changes: Partial<Connection> = {}): Connection {
  return {
    label: 'Main account',
    status: 'ok',
    reason: null,
    needs_new_key: false,
    key_saved_at: ago(3 * DAY),
    checked_at: ago(2 * MINUTE),
    checks: {
      read_only: true,
      personal_key: true,
      no_withdraw: true,
      ip_bound: true,
      unified: true,
    },
    key_expires_at: ahead(70 * DAY),
    margin_mode: 'isolated',
    last_sync_at: ago(2 * MINUTE),
    failing_since: null,
    stale: false,
    equity: {
      usd: 12_480.52,
      read_at: ago(2 * MINUTE),
      coins: [
        {
          coin: 'USDT',
          wallet: 12_310.4,
          equity: 12_480.52,
          usd_value: 12_480.52,
          position_im: 1_236.75,
          order_im: 0,
        },
      ],
    },
    fees: { maker: 0.0002, taker: 0.00055, read_at: ago(3 * HOUR) },
    ...changes,
  }
}

export const connected = (changes: Partial<Connection> = {}): Account => ({
  available: true,
  worker_ips: WORKER_IPS,
  connection: connection(changes),
})

/** A key that was saved and not checked yet. */
export const firstCheck = (changes: Partial<Connection> = {}): Account =>
  connected({
    status: 'checking',
    key_saved_at: ago(20_000),
    checked_at: null,
    checks: {
      read_only: null,
      personal_key: null,
      no_withdraw: null,
      ip_bound: null,
      unified: null,
    },
    key_expires_at: null,
    margin_mode: null,
    last_sync_at: null,
    stale: true,
    equity: null,
    fees: null,
    ...changes,
  })

export function figures(changes: Partial<Figures> = {}): Figures {
  return {
    equity_source: 'manual',
    equity_usd: 15_000,
    equity_problem: null,
    equity_message: null,
    manual_equity_usd: 15_000,
    bybit_equity_usd: 20_000,
    bybit_equity_read_at: ago(2 * MINUTE),
    bybit_equity_old: false,
    fee_per_side: 0.00055,
    fee_source: 'account',
    fee_read_at: ago(3 * HOUR),
    fee_old: false,
    ...changes,
  }
}

export function position(changes: Partial<Position> = {}): Position {
  return {
    symbol: 'BTCUSDT',
    instrument: 'BTCUSDT@bybit-perp',
    position_idx: 0,
    side: 'long',
    qty: 0.12,
    entry_price: 101_250,
    mark_price: 103_100.5,
    liq_price: 91_420,
    leverage: 10,
    margin: 1_215,
    settle_coin: 'USDT',
    auto_add_margin: false,
    unrealised_pnl: 222.06,
    stop: 98_000,
    stop_covers_all: true,
    take_profit: 110_000,
    trailing_stop: null,
    exits: [
      { kind: 'take_profit', price: 110_000, qty: 0.05, source: 'order' },
      { kind: 'stop', price: 98_000, qty: null, source: 'position' },
    ],
    opened_at: ago(26 * HOUR),
    read_at: ago(2 * MINUTE),
    ...changes,
  }
}

export const positions = (): Position[] => [
  position(),
  position({
    symbol: 'DOGEUSDT',
    instrument: null,
    side: 'short',
    qty: 1_500,
    entry_price: 0.1832,
    mark_price: 0.1871,
    liq_price: null,
    leverage: 3,
    margin: 91.6,
    unrealised_pnl: -5.85,
    stop: null,
    stop_covers_all: false,
    take_profit: null,
    exits: [],
    opened_at: null,
  }),
]

export function fill(changes: Partial<Fill> = {}): Fill {
  return {
    exec_id: 'e-1',
    order_id: 'o-1',
    symbol: 'BTCUSDT',
    instrument: 'BTCUSDT@bybit-perp',
    ts: ago(26 * HOUR),
    side: 'buy',
    kind: 'trade',
    qty: 0.12,
    closed_qty: 0,
    price: 101_250,
    fee: 6.68,
    fee_coin: 'USDT',
    maker: false,
    trade_plan_id: null,
    ...changes,
  }
}

export const fills = (): Fill[] => [
  fill({
    exec_id: 'e-3',
    ts: ago(3 * HOUR),
    symbol: 'DOGEUSDT',
    instrument: null,
    side: 'sell',
    qty: 1_500,
    price: 0.1832,
    fee: -0.0549,
    maker: true,
  }),
  fill({
    exec_id: 'e-2',
    ts: ago(9 * HOUR),
    kind: 'settlement',
    qty: 0.12,
    price: 102_040.5,
    fee: 1.22,
  }),
  fill(),
]

export interface SeedAccount {
  account?: Account
  /** null: leave the query unseeded. */
  positions?: Position[] | null
  fills?: FillPage | null
}

export function seedAccount(
  client: QueryClient,
  {
    account = connected(),
    positions: held = positions(),
    fills: page = { executions: fills(), next: null },
  }: SeedAccount = {},
) {
  client.setQueryData(accountKeys.status, account)
  if (held) client.setQueryData(accountKeys.positions, { positions: held })
  if (page) client.setQueryData(accountKeys.fills, page)
}
