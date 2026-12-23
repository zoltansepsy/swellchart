import { SCREENS, type Screen } from '@/app/nav'
import { useAccountConnected } from '@/features/account/queries'

/** The screens this member's navigation shows. */
export function useScreens(): readonly Screen[] {
  const connected = useAccountConnected()
  return SCREENS.filter((s) => !s.whenConnected || connected)
}
