import { Bell } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { Button } from '@/components/ui/button'
import { FOLLOW_NONE } from '@/features/settings/followNoneText'
import { useWatchlist } from '@/features/settings/queries'

/** The empty tray. A member who follows no market is told so: nothing would arrive for them. */
export function NothingNew({ onNavigate }: { onNavigate: () => void }) {
  const none = useWatchlist().data?.instruments.length === 0
  return (
    <EmptyState
      compact
      icon={Bell}
      title={none ? 'You follow no market' : 'Nothing new'}
      action={
        <Button asChild variant={none ? 'default' : 'outline'} className="h-10 md:h-8">
          <Link to={none ? '/settings/instruments' : '/settings/alerts'} onClick={onNavigate}>
            {none ? 'Choose markets' : 'Choose alerts'}
          </Link>
        </Button>
      }
    >
      {none ? FOLLOW_NONE : 'Alerts about your plans, counts and gaps appear here.'}
    </EmptyState>
  )
}
