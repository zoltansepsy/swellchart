/**
 * How old the figures of the Bybit account are. Kept apart from statusText.ts: the shell needs
 * these and should not load every status text for them.
 */
import type { Account, Connection } from '@/lib/account'

/** As the server's own rule for `stale`, for when its last answer is no longer new. */
const OLD_AFTER = 15 * 60_000

/** Whether something read at `iso` (null: never) was read more than 15 minutes before `now`. */
export const readLongAgo = (iso: string | null, now: number): boolean =>
  iso === null || now - Date.parse(iso) > OLD_AFTER

/**
 * Whether a position may have changed since it was read: it is dated by the read that brought it,
 * not by the account's last full sync. `flagged`: the server's own `old`, where it gives one.
 */
export const positionOld = (readAt: string, at: number, flagged = false): boolean =>
  flagged || readLongAgo(readAt, at)

/** Whether the account's figures may be out of date. */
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
