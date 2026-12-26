import { useState } from 'react'

import { useLayout } from '@/app/layout'
import { Hint } from '@/components/Hint'
import { label } from '@/features/help/terms'
import { useNews } from '@/features/news/api'
import { NewsFilters } from '@/features/news/NewsFilters'
import { NewsList } from '@/features/news/NewsList'
import type { NewsFilter } from '@/lib/news'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

export const SCREEN_LIMIT = 50
const ALL: NewsFilter = { topic: null, source: null }

/** Crypto and US macro headlines, newest first. Context, never a signal. */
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
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const phone = useLayout().mode === 'phone'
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
          <p className="text-xs text-muted-foreground">
            “{label('received')}” is when this app got the headline, in your local time.{' '}
            <Hint term="received" bare />
          </p>
          <NewsFilters filter={filter} onChange={setFilter} />
        </header>
        <NewsList
          query={query}
          filter={filter}
          onShowAll={() => setFilter(ALL)}
          openId={openId}
          older
        />
      </div>
    </div>
  )
}
