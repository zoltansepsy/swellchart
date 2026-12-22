import { Bell } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { formatClock } from '@/lib/format'
import type { AlertItem } from '@/lib/telegram'
import { alertStatusText, alertTypeLabel } from './alertLabels'
import { SettingsSkeleton } from './SettingsSkeleton'
import { useRecentAlerts } from './telegramQueries'

/** A link to the screen: in the app when it points at this app, else as it is. */
function OpenLink({ href, label }: { href: string; label: string }) {
  let url: URL
  try {
    url = new URL(href)
  } catch {
    return null
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
  const className = 'shrink-0 text-sm underline underline-offset-3'
  return url.origin === window.location.origin ? (
    <Link to={url.pathname + url.search} aria-label={label} className={className}>
      Open
    </Link>
  ) : (
    <a href={href} target="_blank" rel="noreferrer" aria-label={label} className={className}>
      Open
    </a>
  )
}

function Row({ item, now }: { item: AlertItem; now: Date }) {
  return (
    <li className="flex items-start justify-between gap-3 px-4 py-2">
      <div className="flex min-w-0 flex-col">
        <span className="text-xs text-muted-foreground">
          {alertTypeLabel(item.type)} · {formatClock(item.created_at, now)}
        </span>
        <span className="text-sm break-words">{item.summary}</span>
        <span className="text-xs text-muted-foreground">{alertStatusText(item, now)}</span>
      </div>
      {item.link && <OpenLink href={item.link} label={`Open: ${item.summary}`} />}
    </li>
  )
}

/** The last 20 alerts and what happened to each. */
export function RecentAlerts() {
  const query = useRecentAlerts()
  return (
    <section aria-label="Recent alerts" className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">Recent alerts</h3>
      <QueryStates
        query={query}
        label="alerts"
        skeleton={<SettingsSkeleton />}
        isEmpty={(data) => data.alerts.length === 0}
        empty={
          <EmptyState icon={Bell} title="No alerts yet.">
            Alerts you get by Telegram are listed here.
          </EmptyState>
        }
      >
        {(data) => {
          const now = new Date()
          return (
            <ul className="divide-y overflow-hidden rounded-lg border bg-card">
              {data.alerts.map((item) => (
                <Row key={item.id} item={item} now={now} />
              ))}
            </ul>
          )
        }}
      </QueryStates>
    </section>
  )
}
