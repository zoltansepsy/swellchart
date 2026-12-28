import { Bell } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { Button } from '@/components/ui/button'
import { FOLLOW_NONE_EFFECT } from '@/features/settings/followNoneText'
import { useWatchlist } from '@/features/settings/queries'

const HEADING = 'You follow no market'

/** True only once the list of followed markets has been read and is empty. */
const useFollowsNone = () => useWatchlist().data?.instruments.length === 0

function ChooseMarkets({ onNavigate }: { onNavigate: () => void }) {
  return (
    <Button asChild className="h-10 md:h-8">
      <Link to="/settings/instruments" onClick={onNavigate}>
        Choose markets
      </Link>
    </Button>
  )
}

/** The empty tray. A member who follows no market is told so. */
export function NothingNew({ onNavigate }: { onNavigate: () => void }) {
  const none = useFollowsNone()
  return (
    <EmptyState
      compact
      icon={Bell}
      title={none ? HEADING : 'Nothing new'}
      action={
        none ? (
          <ChooseMarkets onNavigate={onNavigate} />
        ) : (
          <Button asChild variant="outline" className="h-10 md:h-8">
            <Link to="/settings/alerts" onClick={onNavigate}>
              Choose alerts
            </Link>
          </Button>
        )
      }
    >
      {none ? FOLLOW_NONE_EFFECT : 'Alerts about your plans, counts and gaps appear here.'}
    </EmptyState>
  )
}

/**
 * The same above a tray that is not empty: events about counts, gaps and feeds are shared rows
 * that everybody gets, so the tray fills also for a member who follows no market.
 */
export function FollowsNoneNote({ onNavigate }: { onNavigate: () => void }) {
  if (!useFollowsNone()) return null
  return (
    <div className="flex flex-col items-start gap-2 border-b px-3 py-2">
      <div>
        <h3 className="text-sm font-medium">{HEADING}</h3>
        <p className="text-xs text-muted-foreground">{FOLLOW_NONE_EFFECT}</p>
      </div>
      <ChooseMarkets onNavigate={onNavigate} />
    </div>
  )
}
