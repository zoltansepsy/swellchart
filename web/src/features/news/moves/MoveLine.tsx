import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  ExternalLink,
  TriangleAlert,
} from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'

import { Fact, FactGrid } from '@/components/Fact'
import { Button } from '@/components/ui/button'
import { instrumentName } from '@/features/instruments/instruments'
import { useShowMarketOnChart } from '@/features/news/moves/showOnChart'
import {
  CONTEXT,
  headlineCount,
  headlineTime,
  inMinutes,
  moveMinutes,
  movePrice,
  moveSpan,
  moveWords,
  NO_HEADLINE,
  NOT_CONNECTED,
  NOT_IN_USE,
  NOT_THE_CAUSE,
  percent,
  usualSize,
} from '@/features/news/moves/text'
import { externalHref, openWords, shortened } from '@/features/news/text'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import type { MoveHeadline, PriceMove } from '@/lib/moves'
import { cn } from '@/lib/utils'

function HeadlineRow({ headline: h, move }: { headline: MoveHeadline; move: PriceMove }) {
  const [whole, setWhole] = useState(false)
  const titleId = useId()
  const href = externalHref(h.link)
  // Only a post has an author; posts are long at times.
  const short = h.author ? shortened(h.title) : null
  return (
    <li className="flex flex-col gap-0.5">
      <p id={titleId} className="text-sm wrap-anywhere">
        {whole ? h.title : (short ?? h.title)}
      </p>
      <div className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
        <span className="price">{headlineTime(h, move)}</span>
        <span className="wrap-anywhere">{h.author ? `Post by @${h.author}` : h.name}</span>
        {h.similar > 0 && <span>+{h.similar} with the same title</span>}
        {h.edited_at && <span>Edited later</span>}
        <span className="ml-auto flex items-center gap-1">
          {short !== null && (
            <Button
              variant="ghost"
              size="xs"
              className="pointer-coarse:h-10"
              aria-describedby={titleId}
              onClick={() => setWhole(!whole)}
            >
              {whole ? 'Show less' : 'Show all'}
            </Button>
          )}
          {href && (
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              aria-describedby={titleId}
              className="inline-flex items-center gap-1 rounded-sm px-1 underline underline-offset-2 outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:min-h-10"
            >
              {openWords(href)}
              <ExternalLink aria-hidden className="size-3" />
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          )}
        </span>
      </div>
    </li>
  )
}

/** Everything about one move. */
function MoveBody({
  move: m,
  instrument,
  id,
}: {
  move: PriceMove
  instrument: Instrument | undefined
  id: string
}) {
  const showOnChart = useShowMarketOnChart()
  const minutes = inMinutes(moveMinutes(m))
  const missing =
    m.tree_connected === true ? null : m.tree_connected === null ? NOT_IN_USE : NOT_CONNECTED
  return (
    <div id={id} className="flex flex-col gap-3 pt-1 pb-3">
      <FactGrid>
        <Fact
          term="sudden-move"
          label="Change"
          value={`${m.direction === 'up' ? '+' : '−'}${percent(m.size)}`}
          note={`in ${minutes}`}
        />
        <Fact
          term="usual-move"
          value={usualSize(m.usual_size)}
          note={`in ${inMinutes(m.window_minutes)} at this hour`}
        />
        <Fact
          term="price-after"
          value={movePrice(m.to_price, instrument)}
          note={instrument ? instrumentName(instrument) : m.instrument}
        />
        <Fact term="move-span" value={moveSpan(m)} note="your time" />
      </FactGrid>
      <div className="flex flex-col gap-1">
        {m.headlines.length > 0 && (
          <>
            <h3 className="text-xs text-muted-foreground">Published around that time</h3>
            <ul className="flex flex-col gap-2">
              {m.headlines.map((h) => (
                <HeadlineRow key={h.id} headline={h} move={m} />
              ))}
            </ul>
          </>
        )}
        {m.headlines.length === 0 && <p className="text-sm">{NO_HEADLINE}</p>}
        {m.headlines_left_out > 0 && (
          <p className="text-xs text-muted-foreground">
            {m.headlines_left_out} more published around that time, not listed.
          </p>
        )}
      </div>
      {missing && (
        <p className="flex items-start gap-1 text-xs text-muted-foreground">
          <TriangleAlert aria-hidden className="mt-0.5 size-3 shrink-0 text-warning" />
          <span>{missing}</span>
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {m.headlines.length > 0 ? NOT_THE_CAUSE : CONTEXT}
      </p>
      {instrument && (
        <div className="flex flex-col items-start gap-1">
          <Button
            variant="outline"
            size="sm"
            className="pointer-coarse:h-10"
            onClick={() => showOnChart(instrument.key)}
          >
            Show on chart
          </Button>
          <p className="text-xs text-muted-foreground">
            Opens the 15-minute chart at its newest candles, not at the time of the move.
          </p>
        </div>
      )}
    </div>
  )
}

/** One move in one line; pressed, everything about it. */
export function MoveLine({
  move: m,
  instrument,
  open,
  onToggle,
  reveal,
}: {
  move: PriceMove
  instrument: Instrument | undefined
  open: boolean
  onToggle: () => void
  /** The one a link named: brought into view once. */
  reveal?: boolean
}) {
  const bodyId = useId()
  const row = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (reveal) row.current?.scrollIntoView?.({ block: 'start' })
  }, [reveal])
  const Icon = m.direction === 'up' ? ArrowUpRight : ArrowDownRight
  return (
    <li ref={row} className="scroll-mt-2">
      <button
        type="button"
        data-move={m.id}
        aria-expanded={open}
        aria-controls={open ? bodyId : undefined}
        onClick={onToggle}
        className="flex min-h-11 w-full items-center gap-3 rounded-sm py-1.5 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <time dateTime={m.ended_at} className="price text-xs text-muted-foreground">
          {formatClock(m.ended_at, new Date(m.ended_at))}
        </time>
        <Icon aria-hidden className="size-4 shrink-0" />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="text-sm font-medium">{moveWords(m)}</span>
          <span className="text-xs text-muted-foreground">
            to <span className="price">{movePrice(m.to_price, instrument)}</span> ·{' '}
            {headlineCount(m)}
          </span>
        </span>
        <ChevronDown
          aria-hidden
          className={cn('size-4 shrink-0 text-muted-foreground', open && 'rotate-180')}
        />
      </button>
      {open && <MoveBody id={bodyId} move={m} instrument={instrument} />}
    </li>
  )
}
