import { Bell } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { lazy, Suspense, useRef, useState } from 'react'
import { Link } from 'react-router'

import { IconButton } from '@/components/IconButton'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  describeEvent,
  EVENT_META,
  eventHref,
  nextStep,
  type EventRow,
} from '@/features/live/events'
import { instrumentName, useInstruments } from '@/features/instruments/instruments'
import { needsAnswer, useMatches } from '@/features/matches/queries'
import { TrayMatches } from '@/features/matches/TrayMatches'
import { formatClock } from '@/lib/format'
import { useLive } from '@/stores/live'
import { useMatchReview } from '@/stores/matchReview'
import { useUi } from '@/stores/ui'

// Loaded when the tray is first opened: they ask what the member follows.
const NothingNew = lazy(() => import('./NothingNew').then((m) => ({ default: m.NothingNew })))
const FollowsNoneNote = lazy(() =>
  import('./NothingNew').then((m) => ({ default: m.FollowsNoneNote })),
)

/**
 * The bell with this session's live events, newest first, and above them the Bybit trades that wait
 * for an answer. New ones slide in; no pop-ups.
 */
export function NotificationTray({ defaultOpen = false }: { defaultOpen?: boolean }) {
  const events = useLive((s) => s.events)
  const unread = useLive((s) => s.unread)
  const markRead = useLive((s) => s.markRead)
  const select = useUi((s) => s.select)
  const { data: instruments } = useInstruments()
  const [open, setOpen] = useState(defaultOpen)
  const bell = useRef<HTMLButtonElement>(null)
  // Opening the tray does not clear these: only an answer does.
  const waiting = useMatches().data?.matches.filter(needsAnswer) ?? []
  const count = unread + waiting.length
  const label = [
    'Notifications',
    waiting.length > 0 &&
      `${waiting.length} ${waiting.length === 1 ? 'trade' : 'trades'} to confirm`,
    unread > 0 && `${unread} unread`,
  ]
    .filter(Boolean)
    .join(', ')

  const nameFor = (key: string) => {
    const found = instruments?.find((i) => i.key === key)
    return found ? instrumentName(found) : key
  }
  const change = (next: boolean) => {
    setOpen(next)
    if (next) markRead()
  }

  // As for an event: what closes the tray gives the focus back to the bell.
  const leave = () => {
    bell.current?.focus()
    setOpen(false)
  }

  const item = (row: EventRow) => {
    const { icon: Icon, selects } = EVENT_META[row.type]
    const { title, detail } = describeEvent(row, nameFor)
    const next = nextStep(row)
    const body = (
      <>
        <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="text-sm">{title}</span>
          {detail && <span className="text-xs text-muted-foreground">{detail}</span>}
          {next && <span className="text-xs text-muted-foreground">{next}</span>}
        </span>
        <time dateTime={row.ts} className="price text-xs text-muted-foreground">
          {formatClock(row.ts)}
        </time>
      </>
    )
    const classes = 'flex w-full items-start gap-2 px-3 py-2 text-left'
    if (selects && row.ref_id) {
      const id = row.ref_id
      return (
        <button
          type="button"
          className={`${classes} outline-none hover:bg-accent focus-visible:bg-accent`}
          onClick={() => {
            // This item disappears with the popover; focus the bell first, so a sheet that opens
            // next remembers it and gives focus back to it.
            bell.current?.focus()
            select({ kind: selects, id })
            setOpen(false)
          }}
        >
          {body}
        </button>
      )
    }
    const href = eventHref(row)
    if (href) {
      return (
        <Link
          to={href}
          className={`${classes} outline-none hover:bg-accent focus-visible:bg-accent`}
          onClick={() => {
            bell.current?.focus()
            setOpen(false)
          }}
        >
          {body}
        </Link>
      )
    }
    return <div className={classes}>{body}</div>
  }

  return (
    <Popover open={open} onOpenChange={change}>
      <PopoverTrigger asChild>
        {/* The tooltip says what the number on the bell counts. */}
        <IconButton ref={bell} label={label} className="relative">
          <Bell />
          {count > 0 && (
            <span className="absolute -top-0.5 -right-0.5 min-w-4 rounded-full bg-primary px-1 text-xs text-primary-foreground">
              {count > 9 ? '9+' : count}
            </span>
          )}
        </IconButton>
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="flex max-h-[min(var(--radix-popover-content-available-height),32rem)] w-[min(22rem,calc(100vw-1rem))] flex-col p-0"
      >
        <h2 className="border-b px-3 py-2 text-sm font-medium">Notifications</h2>
        {/* One scroll for the trades and the events: on a short screen both must be reachable. */}
        <div className="flex min-h-0 flex-col gap-2.5 overflow-y-auto">
          {waiting.length > 0 && (
            <TrayMatches
              matches={waiting}
              instruments={instruments}
              onOpen={(match) => {
                // As for an event: the dialog gives the focus back to the bell.
                bell.current?.focus()
                useMatchReview.getState().open(match)
                setOpen(false)
              }}
              onNavigate={() => {
                bell.current?.focus()
                setOpen(false)
              }}
            />
          )}
          {(events.length > 0 || waiting.length > 0) && (
            <Suspense fallback={null}>
              <FollowsNoneNote onNavigate={leave} />
            </Suspense>
          )}
          {events.length === 0 ? (
            waiting.length === 0 && (
              <Suspense fallback={null}>
                <NothingNew onNavigate={leave} />
              </Suspense>
            )
          ) : (
            <ol aria-label="Recent events" className="divide-y">
              <AnimatePresence initial={false}>
                {events.map((row) => (
                  <motion.li
                    key={row.id}
                    initial={{ opacity: 0, y: -8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.2 }}
                  >
                    {item(row)}
                  </motion.li>
                ))}
              </AnimatePresence>
            </ol>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}
