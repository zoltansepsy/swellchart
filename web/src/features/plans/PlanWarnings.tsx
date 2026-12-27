import { Info, TriangleAlert } from 'lucide-react'
import { useId, type ReactNode } from 'react'

import { positionOld } from '@/features/account/freshness'
import { stampText } from '@/features/account/text'
import { useServerNow } from '@/features/account/useServerNow'
import { useReleaseNow } from '@/features/context/api'
import { dueReleases, warningText } from '@/features/context/releases'
import { label } from '@/features/help/terms'
import { notEnded } from '@/features/plans/filters'
import { sortWarnings, warningInfo } from '@/features/plans/format'
import { useFlatWhenPlanned } from '@/features/trend/PlanTrendNote'
import { isBitcoinKey } from '@/features/trend/text'
import type { Plan } from '@/lib/plans'
import { cn } from '@/lib/utils'

interface Item {
  key: string
  body: ReactNode
}

/**
 * Everything that needs the member's attention, in one box at the top of the card: the server's
 * warnings worst first (its message has the figures; the action says what the member can do), then
 * what the app adds itself (the trend filter, a release that is close). On old position figures
 * nothing is red, and every position message says from when they are. An ended plan raises no
 * alarm: its warnings are kept as what was said when it was made, without a thing to do.
 */
export function PlanWarnings({ plan }: { plan: Plan }) {
  const againstFilter =
    notEnded(plan.status) && plan.side === 'long' && isBitcoinKey(plan.analysis_instrument)
  return againstFilter ? <WithFilter plan={plan} /> : <Box plan={plan} />
}

function WithFilter({ plan }: { plan: Plan }) {
  return <Box plan={plan} flat={useFlatWhenPlanned(plan.as_of)} />
}

function Box({ plan, flat }: { plan: Plan; flat?: boolean }) {
  const id = useId()
  const at = useServerNow()
  const releases = useReleaseNow()
  const position = plan.position
  const old = !!position && positionOld(position.read_at, at, position.old)
  const ended = !notEnded(plan.status)
  const calm = old || ended
  const items: Item[] = sortWarnings(plan.warnings).map((w, i) => {
    const info = warningInfo(w.code)
    // The page can be open for longer than the server's answer stays fresh.
    const asOf =
      old && w.code.startsWith('position_') && !w.message.includes('As of ')
        ? ` As of ${stampText(position.read_at)}.`
        : ''
    return {
      key: `${w.code}-${i}`,
      body: (
        <>
          <span className={cn('font-medium', info.severe && !calm && 'text-destructive')}>
            {info.title}.
          </span>{' '}
          {w.message}
          {asOf}
          {info.action && !ended && <span className="text-muted-foreground"> {info.action}</span>}
        </>
      ),
    }
  })
  if (plan.counter_trend && !plan.warnings.some((w) => w.code === 'counter_trend')) {
    items.push({
      key: 'counter',
      body: (
        <>
          <span className="font-medium">{label('against-trend')}.</span> The next longer candles{' '}
          {ended ? 'pointed' : 'point'} the other way.
        </>
      ),
    })
  }
  if (flat) {
    items.push({
      key: 'filter',
      body: (
        <>
          <span className="font-medium">Against the trend filter.</span> It is flat for the day this
          plan was made, which means stand aside on the long side. The plan and its size are
          unchanged.
        </>
      ),
    })
  }
  if (releases.data && !ended) {
    for (const r of dueReleases(releases.data, releases.now)) {
      items.push({ key: `${r.event}:${r.ts}`, body: warningText(r, releases.now) })
    }
  }
  if (items.length === 0) return null
  const Icon = ended ? Info : TriangleAlert
  const severe = !calm && plan.warnings.some((w) => warningInfo(w.code).severe)
  return (
    <div
      className={cn(
        'flex flex-col gap-2 rounded-lg border p-3',
        !ended && (severe ? 'border-destructive/60' : 'border-warning/60'),
      )}
    >
      <p
        id={id}
        className={cn(
          'flex items-center gap-2 text-sm font-medium',
          ended ? 'text-muted-foreground' : severe ? 'text-destructive' : 'text-warning',
        )}
      >
        <Icon aria-hidden className="size-4 shrink-0" />
        {ended
          ? 'Warnings when the plan was made'
          : items.length === 1
            ? '1 thing needs your attention'
            : `${items.length} things need your attention`}
      </p>
      <ul aria-label="Warnings" aria-describedby={id} className="flex flex-col gap-2 text-sm">
        {items.map((item) => (
          <li key={item.key} className="min-w-0 break-words">
            {item.body}
          </li>
        ))}
      </ul>
    </div>
  )
}
