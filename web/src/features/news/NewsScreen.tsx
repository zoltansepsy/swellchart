import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { useLayout } from '@/app/layout'
import { Hint } from '@/components/Hint'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { label } from '@/features/help/terms'
import { useNews } from '@/features/news/api'
import { useMoves } from '@/features/news/moves/api'
import { todayCount } from '@/features/news/moves/days'
import { MovesList } from '@/features/news/moves/MovesList'
import { NewsFilters } from '@/features/news/NewsFilters'
import { NewsList } from '@/features/news/NewsList'
import type { NewsFilter } from '@/lib/news'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

export const SCREEN_LIMIT = 50
const ALL: NewsFilter = { topic: null, source: null }

/**
 * Crypto and US macro headlines, and Bitcoin's sudden moves, newest first. Context, never a
 * signal. `?tab=moves` opens the moves, `?move=<id>` one of them (the Telegram message's link).
 */
export function NewsScreen({
  initialFilter = ALL,
  openId,
}: {
  /** For stories: the filters to start with and the entry shown expanded. */
  initialFilter?: NewsFilter
  openId?: number
}) {
  const [filter, setFilter] = useState(initialFilter)
  const query = useNews(filter, SCREEN_LIMIT)
  // Held here, so that open folds are still open after a look at the other tab.
  const kept = useState<Set<number>>(new Set())
  const newest = query.data?.pages[0]
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const phone = useLayout().mode === 'phone'
  const [params, setParams] = useSearchParams()
  const move = params.get('move')
  const tab = move !== null || params.get('tab') === 'moves' ? 'moves' : 'headlines'
  // Asked for on both tabs: the number on the tab.
  const moves = useMoves()
  const first = moves.data?.pages[0]
  const today =
    first &&
    todayCount(
      moves.data!.pages.flatMap((p) => p.moves),
      new Date(first.as_of),
      !!moves.hasNextPage,
    )
  return (
    <div className="h-full overflow-y-auto">
      <div
        className={cn(
          'mx-auto flex max-w-3xl flex-col gap-4 p-4',
          inspectorOpen && !phone && 'xl:pr-84',
        )}
      >
        <header className="flex flex-col gap-2">
          <h1 className="text-xl font-semibold">News</h1>
          <p className="text-sm text-muted-foreground">Context, not a signal.</p>
        </header>
        <Tabs
          value={tab}
          onValueChange={(next) =>
            setParams(next === 'moves' ? { tab: 'moves' } : {}, { replace: true })
          }
          className="gap-4"
        >
          {/* 48 px on touch: each tab inside is then more than 40. */}
          <TabsList className="w-full group-data-horizontal/tabs:pointer-coarse:h-12 sm:w-fit">
            <TabsTrigger value="headlines">Headlines</TabsTrigger>
            <TabsTrigger value="moves">Sudden moves{today ? ` · ${today} today` : ''}</TabsTrigger>
          </TabsList>
          <TabsContent value="headlines" className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <p className="text-xs text-muted-foreground">
                “{label('received')}” <Hint term="received" bare /> is when this app got the
                headline, in your local time.
              </p>
              <NewsFilters filter={filter} onChange={setFilter} />
            </div>
            <NewsList
              query={query}
              filter={filter}
              onShowAll={() => setFilter(ALL)}
              openId={openId}
              older
              kept={kept}
            />
          </TabsContent>
          <TabsContent value="moves">
            <MovesList
              query={moves}
              fast={newest && { page: newest, stale: query.isRefetchError || query.isPaused }}
              linked={move === null ? null : Number(move)}
            />
          </TabsContent>
        </Tabs>
      </div>
    </div>
  )
}
