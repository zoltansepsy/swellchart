import type { QueryClient } from '@tanstack/react-query'

import { NewsPanel } from '@/features/news/NewsPanel'
import { NewsScreen } from '@/features/news/NewsScreen'
import type { NewsFilter } from '@/lib/news'
import { resetStores } from '@/test/fixtures'
import {
  busyHeadlines,
  headline,
  newsHeadlines,
  newsPage,
  seedNews,
  seedNewsError,
  seedNewsLoading,
  seedPanelNews,
  troubledSources,
} from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

const etfFromFed: NewsFilter = { topic: 'etf', source: 'fed' }

function Screen({
  seed,
  ...props
}: {
  seed: (client: QueryClient) => void
  initialFilter?: NewsFilter
  openId?: number
}) {
  return (
    <Providers path="/news" seed={seed}>
      <div className="h-dvh">
        <NewsScreen {...props} />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'News/Screen',
  component: NewsScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Default = meta.story({
  render: () => <Screen seed={(c) => seedNews(c, newsPage({ next: 'more' }))} />,
})

export const Loading = meta.story({ render: () => <Screen seed={seedNewsLoading} /> })

export const Empty = meta.story({
  render: () => <Screen seed={(c) => seedNews(c, newsPage({ headlines: [] }))} />,
})

export const FilteredEmpty = meta.story({
  render: () => (
    <Screen
      initialFilter={etfFromFed}
      seed={(c) => seedNews(c, newsPage({ headlines: [] }), { filter: etfFromFed })}
    />
  ),
})

export const Failed = meta.story({
  name: 'Error',
  render: () => <Screen seed={seedNewsError} />,
})

export const SourcesInTrouble = meta.story({
  render: () => <Screen seed={(c) => seedNews(c, newsPage({ sources: troubledSources }))} />,
})

export const LongTitles = meta.story({
  render: () => (
    <Screen
      seed={(c) =>
        seedNews(
          c,
          newsPage({
            headlines: [
              headline(2, {
                title: `An invented headline that ${'goes on and on '.repeat(14)}to its end`,
              }),
              headline(1, { title: `Invented ${'Unbroken'.repeat(30)}`, edited_at: null }),
            ],
          }),
        )
      }
    />
  ),
})

export const Expanded = meta.story({
  render: () => <Screen openId={newsHeadlines.edited.id} seed={(c) => seedNews(c)} />,
})

export const Posts = meta.story({
  render: () => (
    <Screen
      seed={(c) =>
        seedNews(
          c,
          newsPage({
            headlines: busyHeadlines,
            fast_news: { state: 'connected', since: '2026-12-21T09:00:00Z' },
          }),
        )
      }
    />
  ),
})

export const FastNewsLost = meta.story({
  render: () => (
    <Screen
      seed={(c) =>
        seedNews(
          c,
          newsPage({
            headlines: busyHeadlines,
            next: 'more',
            fast_news: { state: 'lost', since: '2026-12-21T14:58:00Z' },
          }),
        )
      }
    />
  ),
})

export const PostsOnlyEmpty = meta.story({
  render: () => (
    <Screen
      initialFilter={{ topic: 'etf', source: null, posts: 'only' }}
      seed={(c) =>
        seedNews(c, newsPage({ headlines: [] }), {
          filter: { topic: 'etf', source: null, posts: 'only' },
        })
      }
    />
  ),
})

export const Panel = meta.story({
  render: () => (
    <Providers seed={(c) => seedPanelNews(c, newsPage({ sources: troubledSources }))}>
      <div className="h-72 overflow-auto bg-card">
        <NewsPanel />
      </div>
    </Providers>
  ),
})
