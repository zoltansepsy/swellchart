import { useNow } from '@/hooks/useNow'
import { useAccount } from './queries'
import { serverNow } from './statusText'

/** The server's time now, to measure the age of its figures from (see `serverNow`). */
export function useServerNow(): number {
  const account = useAccount()
  const now = useNow(30_000)
  return serverNow(account.data, account.dataUpdatedAt, now)
}
