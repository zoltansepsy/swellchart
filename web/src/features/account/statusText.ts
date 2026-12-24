/** Every status and reason of a Bybit connection, in words. */
import type { Account, AccountReason, AccountStatus, Connection } from '@/lib/account'
import { SLOW_CHECK_AFTER } from './queries'

export interface StatusText {
  title: string
  text: string
  action: string | null
}

const RETRY = 'Swellchart tries again every 5 minutes.'
const STEPS = 'the steps in Settings › Bybit connection'
const KEEPS_TRYING = 'Nothing to do: Swellchart keeps trying.'
const TELL_ADMIN = 'Swellchart keeps trying. If it lasts for more than an hour, tell your admin.'
const CAN_DO_HARM =
  'Delete this key at Bybit now. Check your orders, positions, withdrawals and API keys there. ' +
  'Then make a new key with Read-Only chosen, and connect it.'

/** One line per reason. A new reason needs only a line here (and in lib/account.ts). */
const REASONS: Record<AccountReason, { text: string; action: string }> = {
  not_read_only: {
    text: 'This key can trade, so Swellchart deleted its copy.',
    action: CAN_DO_HARM,
  },
  can_withdraw: {
    text: 'This key can withdraw funds, so Swellchart deleted its copy.',
    action: CAN_DO_HARM,
  },
  third_party_key: {
    text: 'This key belongs to another app, so Swellchart deleted its copy.',
    action:
      'Make a new key at Bybit: choose System-generated API keys and keep “API Transaction” as its use, not “Connect to Third-Party Applications”. Then connect it.',
  },
  ip_not_bound: {
    text: 'This key works from any address, so Swellchart deleted its copy.',
    action:
      'Delete this key at Bybit. Make a new one that is bound to the address in Settings › Bybit connection, and connect it.',
  },
  sealing_key_changed: {
    text: 'The server can no longer open your stored key, so it was deleted.',
    action: `Connect your key again. If you no longer have the secret, make a new key by ${STEPS}.`,
  },
  key_rejected: {
    text: 'Bybit does not accept this key, so Swellchart deleted its copy.',
    action:
      'Check that your account is at bybit.com: accounts on Bybit’s regional sites cannot be connected. Check there that the key still exists. Then paste the key and secret exactly as Bybit shows them. If you no longer have the secret, make a new key by the steps in Settings › Bybit connection.',
  },
  key_expired: {
    text: 'This key has expired, so Swellchart deleted its copy.',
    action: `Make a new key by ${STEPS}, bound to the address shown there, and connect it.`,
  },
  ip_mismatch: {
    text: "Bybit refuses the server's address.",
    action: `At Bybit, bind the key to every address in Settings › Bybit connection. ${RETRY}`,
  },
  missing_permission: {
    text: 'The key may not read something Swellchart needs.',
    action: `At Bybit, give the key read access to orders and positions of the unified trading account. If orders and positions are already allowed, tell your admin: the worker’s log names what is missing. ${RETRY}`,
  },
  not_unified: {
    text: 'Your Bybit account is not a unified trading account. Only those can be read.',
    action: `Upgrade the account at Bybit. ${RETRY}`,
  },
  restricted: {
    text: 'Bybit restricts this account or key.',
    action: `Look for a message from Bybit in your account there. ${RETRY}`,
  },
  rate_limited: {
    text: 'Bybit is refusing requests because there are too many.',
    action: KEEPS_TRYING,
  },
  unavailable: { text: 'Bybit cannot be reached.', action: KEEPS_TRYING },
  clock: { text: "Bybit refuses the server's time.", action: TELL_ADMIN },
  unexpected_answer: { text: "Bybit's answer could not be read.", action: TELL_ADMIN },
  relay_down: {
    text: "Swellchart's fixed connection to Bybit is down. Nothing is wrong with your key.",
    action: KEEPS_TRYING,
  },
}

const BY_STATUS: Record<AccountStatus, StatusText> = {
  checking: {
    title: 'Checking the key',
    text: 'This normally takes less than a minute.',
    action: null,
  },
  ok: { title: 'Connected', text: 'Swellchart reads your account. It cannot trade.', action: null },
  failing: {
    title: 'Sync failing',
    text: 'Something went wrong while reading your account.',
    action: TELL_ADMIN,
  },
  blocked: {
    title: 'Bybit blocks the sync',
    text: 'Bybit does not let Swellchart read your account.',
    action: `Check the key and the account at Bybit. ${RETRY}`,
  },
  stopped: {
    title: 'Sync stopped',
    text: 'Swellchart no longer has a key for your account.',
    action: `Connect a new key, made by ${STEPS}.`,
  },
}

/** The check of a new key takes longer than it normally does. */
export const checkingSlowly = (c: Connection, now: number): boolean =>
  c.status === 'checking' && now - Date.parse(c.key_saved_at) >= SLOW_CHECK_AFTER

/** As the server's own rule for `stale`, for when its last answer is no longer new. */
const OLD_AFTER = 15 * 60_000

/** Whether something read at `iso` (null: never) was read more than 15 minutes before `now`. */
export const readLongAgo = (iso: string | null, now: number): boolean =>
  iso === null || now - Date.parse(iso) > OLD_AFTER

/** Whether the figures may be out of date. */
export const isOld = (c: Connection, now: number): boolean =>
  c.stale || readLongAgo(c.last_sync_at, now)

/** The account was read before and is not being read now. `at`: when the server said so. */
export const syncOutage = (c: Connection, at: number): boolean =>
  c.last_sync_at !== null &&
  (readLongAgo(c.last_sync_at, at) || (c.stale && c.status !== 'checking'))

/**
 * The server's time now: the `as_of` of its last answer and the time passed since it came. The
 * device's clock is only used for that difference, so a wrong one does no harm.
 */
export const serverNow = (account: Account | undefined, updatedAt: number, now: number): number =>
  account?.as_of ? Date.parse(account.as_of) + Math.max(0, now - updatedAt) : now

/** The status this app shows: one it does not know reads as failing. */
export const shownStatus = (status: AccountStatus): AccountStatus =>
  Object.hasOwn(BY_STATUS, status) ? status : 'failing'

export function statusText(c: Connection, now: number): StatusText {
  const status = shownStatus(c.status)
  if (status === 'ok') {
    return isOld(c, now)
      ? {
          title: 'Connected, but not up to date',
          text: 'Your account was not fully read in the last 15 minutes. The figures may be old.',
          action: KEEPS_TRYING,
        }
      : BY_STATUS.ok
  }
  const fallback = checkingSlowly(c, now)
    ? {
        title: 'Still checking the key',
        text: 'This takes longer than usual. You can leave this page: Swellchart keeps trying.',
        action: null,
      }
    : BY_STATUS[status]
  const reason =
    c.reason !== null && Object.hasOwn(REASONS, c.reason) ? REASONS[c.reason] : undefined
  return reason ? { title: fallback.title, ...reason } : fallback
}
