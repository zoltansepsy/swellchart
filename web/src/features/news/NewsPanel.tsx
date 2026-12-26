import { useState } from 'react'
import { Link } from 'react-router'

import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { label } from '@/features/help/terms'
import { useNews } from '@/features/news/api'
import { NewsFilters } from '@/features/news/NewsFilters'
import { NewsList } from '@/features/news/NewsList'
import type { NewsFilter } from '@/lib/news'

export const PANEL_LIMIT = 30
const ALL: NewsFilter = { topic: null, source: null }

/** The bottom drawer's News tab: the newest headlines and the way to the full screen. */
export function NewsPanel() {
  const [filter, setFilter] = useState(ALL)
  const query = useNews(filter, PANEL_LIMIT)
  return (
    <div className="flex flex-col gap-2 p-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <NewsFilters filter={filter} onChange={setFilter} />
        <p className="text-sm text-muted-foreground">Context, not a signal.</p>
        <p className="text-xs text-muted-foreground">
          “{label('received')}” <Hint term="received" bare /> is when this app got the headline.
        </p>
        <Button asChild variant="ghost" size="sm" className="ml-auto">
          <Link to="/news">Open the News screen</Link>
        </Button>
      </div>
      <NewsList query={query} filter={filter} onShowAll={() => setFilter(ALL)} compact />
    </div>
  )
}
