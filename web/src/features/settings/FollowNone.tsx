import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { FOLLOW_NONE } from './followNoneText'
import { Notice } from './Notice'
import { useWatchlist } from './queries'

/** Says where it is noticed that a member follows no market, and leads to the switches. */
export function FollowNone() {
  const watchlist = useWatchlist()
  if (watchlist.data?.instruments.length !== 0) return null
  return (
    <Notice className="border-warning/60 bg-warning/10 text-foreground">
      <span className="flex flex-col items-start gap-2">
        {FOLLOW_NONE}
        <Button asChild className="h-10 md:h-8">
          <Link to="/settings/instruments">Choose markets</Link>
        </Button>
      </span>
    </Notice>
  )
}
