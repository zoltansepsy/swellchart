import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { NewsPanel } from '@/features/news/NewsPanel'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { newsHeadlines, newsPage } from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: () => Promise.resolve({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

describe('News drawer tab', () => {
  it('shows the newest thirty, leads to the screen and loads no older ones', async () => {
    const calls = fakeApi({
      'GET /news?all_sources=true&limit=30': [200, newsPage({ next: 'more' })],
    })
    render(
      <Providers>
        <NewsPanel />
      </Providers>,
    )
    expect(await screen.findByText(newsHeadlines.live.title, { exact: false })).toBeInTheDocument()
    expect(calls.map((c) => c.path)).toEqual(['/news?all_sources=true&limit=30'])
    expect(screen.getByText('Context, not a signal.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open the News screen' })).toHaveAttribute(
      'href',
      '/news',
    )
    expect(screen.queryByRole('button', { name: 'Load older' })).toBeNull()
  })

  it('filters what it asks for, and offers all again when nothing matches', async () => {
    fakeApi({
      'GET /news?all_sources=true&limit=30': [200, newsPage()],
      'GET /news?topic=etf&all_sources=true&limit=30': [200, newsPage({ headlines: [] })],
      'GET /news?source=sec&limit=30': [200, newsPage({ headlines: [newsHeadlines.older] })],
    })
    render(
      <Providers>
        <NewsPanel />
      </Providers>,
    )
    await screen.findByText(newsHeadlines.live.title, { exact: false })
    await userEvent.click(screen.getByRole('combobox', { name: 'Topic' }))
    await userEvent.click(screen.getByRole('option', { name: 'ETFs' }))
    await screen.findByRole('heading', { name: 'No headlines match these filters' })
    await userEvent.click(screen.getByRole('button', { name: 'Show all' }))
    await screen.findByText(newsHeadlines.live.title, { exact: false })
    await userEvent.click(screen.getByRole('combobox', { name: 'Source' }))
    await userEvent.click(screen.getByRole('option', { name: 'SEC' }))
    expect(await screen.findByText(newsHeadlines.older.title, { exact: false })).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
  })
})
