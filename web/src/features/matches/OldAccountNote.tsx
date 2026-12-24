import { useAccount } from '@/features/account/queries'
import { isOld } from '@/features/account/statusText'
import { stampText } from '@/features/account/text'
import { useNow } from '@/hooks/useNow'

/** Says when the Bybit account was last read, if that is too long ago to trust the list. */
export function OldAccountNote({ stale }: { stale: boolean }) {
  const connection = useAccount().data?.connection
  const now = useNow(60_000)
  if (!connection?.last_sync_at || !(stale || isOld(connection, now))) return null
  return (
    <p className="text-sm text-warning">
      Your Bybit account was last read {stampText(connection.last_sync_at)}. Newer fills may be
      missing.
    </p>
  )
}
