import { focusManager, onlineManager } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi, afterEach } from 'vitest'

import { NewsScreen, SCREEN_LIMIT } from '@/features/news/NewsScreen'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { headline, newsHeadlines, newsPage, seedNews } from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: () => Promise.resolve({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.useRealTimers()
  focusManager.setFocused(undefined)
  onlineManager.setOnline(true)
})

function show(seed?: Parameters<typeof Providers>[0]['seed']) {
  return render(
    <Providers path="/news" seed={seed}>
      <NewsScreen />
    </Providers>,
  )
}

const FIRST = `GET /news?all_sources=true&limit=${SCREEN_LIMIT}`
const titles = () => screen.getAllByRole('listitem').map((li) => li.querySelector('p')!.textContent)

describe('News screen', () => {
  it('lists the entries newest first, under their days, with source and topic', () => {
    show((c) => seedNews(c))
    expect(screen.getByText('Context, not a signal.')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'Today',
      'Fri 18 Dec',
    ])
    const found = titles()
    expect(found).toHaveLength(5)
    expect(found[0]).toContain(newsHeadlines.live.title)
    expect(found[4]).toContain(newsHeadlines.older.title)
    const [first] = screen.getAllByRole('listitem')
    expect(within(first!).getByText('CoinDesk')).toBeInTheDocument()
    expect(within(first!).getByText('ETFs')).toBeInTheDocument()
    expect(within(first!).getByText(/^Received \d\d:05$/)).toBeInTheDocument()
  })

  it('opens an article in a new tab', () => {
    show((c) => seedNews(c, newsPage({ headlines: [newsHeadlines.live] })))
    const link = screen.getByRole('link', { name: /^Open\b.*new tab/ })
    expect(link).toHaveAccessibleDescription(newsHeadlines.live.title)
    expect(link).toHaveAttribute('href', newsHeadlines.live.link)
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('shows markup in a feed as text, and no link for an address that is not one', async () => {
    const title = '<b>Invented</b><img src=x onerror=alert(1)>'
    const summary = '<script>alert(1)</script>'
    const { container } = show((c) =>
      seedNews(
        c,
        newsPage({ headlines: [headline(1, { title, summary, link: 'javascript:alert(1)' })] }),
      ),
    )
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    expect(screen.getByText(title)).toBeInTheDocument()
    expect(screen.getByText(summary)).toBeInTheDocument()
    expect(container.querySelector('b, img, script')).toBeNull()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('says when an entry was edited', async () => {
    show((c) => seedNews(c, newsPage({ headlines: [newsHeadlines.edited] })))
    const item = screen.getByRole('listitem')
    expect(within(item).getByText(/^Edit seen \d\d:40$/)).toBeInTheDocument()
    const details = within(item).getByRole('button', { name: 'Details' })
    expect(details).toHaveAttribute('aria-expanded', 'false')
    expect(details).toHaveAccessibleDescription(new RegExp(newsHeadlines.edited.title))
    details.focus()
    await userEvent.keyboard('{Enter}')
    expect(details).toHaveAttribute('aria-expanded', 'true')
    expect(within(item).getByText(/wording seen at \d\d:40.*3 versions/)).toBeInTheDocument()
    expect(within(item).getByText(newsHeadlines.edited.summary!)).toBeInTheDocument()
  })

  it('does not present an entry that was not live as just received', async () => {
    show((c) => seedNews(c, newsPage({ headlines: [newsHeadlines.notLive, newsHeadlines.noTime] })))
    const [published, untimed] = screen.getAllByRole('listitem')
    expect(within(published!).getByText(/^Published \d\d:00$/)).toBeInTheDocument()
    expect(within(untimed!).getByText(/^First read \d\d:15$/)).toBeInTheDocument()
    expect(screen.getAllByText('Not received live')).toHaveLength(2)
    expect(screen.queryByText(/^Received/)).toBeNull()
    await userEvent.click(within(untimed!).getByRole('button', { name: 'Details' }))
    expect(within(untimed!).getByText('No time given')).toBeInTheDocument()
  })

  it('has its own loading, empty and error states', async () => {
    fakeApi({ [FIRST]: () => new Promise<never>(() => {}) })
    const loading = show()
    expect(screen.getByRole('status', { name: /news/i })).toBeInTheDocument()
    loading.unmount()

    fakeApi({ [FIRST]: [200, newsPage({ headlines: [] })] })
    const empty = show()
    expect(await screen.findByRole('heading', { name: 'No headlines yet' })).toBeInTheDocument()
    empty.unmount()

    // An API without this endpoint.
    fakeApi({ [FIRST]: [404, { detail: 'Not Found' }] })
    show()
    expect(await screen.findByRole('alert')).toHaveTextContent('News is not available yet')
    expect(screen.queryByText('Not Found')).toBeNull()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('filters by topic and source, and offers all again when nothing matches', async () => {
    const calls = fakeApi({
      [FIRST]: [200, newsPage()],
      [`GET /news?topic=etf&all_sources=true&limit=${SCREEN_LIMIT}`]: [
        200,
        newsPage({ headlines: [] }),
      ],
      [`GET /news?topic=etf&source=sec&limit=${SCREEN_LIMIT}`]: [200, newsPage({ headlines: [] })],
    })
    show()
    await screen.findByText(newsHeadlines.older.title, { exact: false })
    await userEvent.click(screen.getByRole('combobox', { name: 'Topic' }))
    await userEvent.click(screen.getByRole('option', { name: 'ETFs' }))
    await screen.findByRole('heading', { name: 'No headlines match these filters' })
    await userEvent.click(screen.getByRole('combobox', { name: 'Source' }))
    await userEvent.click(screen.getByRole('option', { name: 'SEC' }))
    await screen.findByRole('heading', { name: 'No headlines match these filters' })
    expect(calls.at(-1)!.path).toBe(`/news?topic=etf&source=sec&limit=${SCREEN_LIMIT}`)
    await userEvent.click(screen.getByRole('button', { name: 'Show all' }))
    expect(await screen.findByText(newsHeadlines.older.title, { exact: false })).toBeInTheDocument()
  })

  it('loads older entries', async () => {
    const next = '2026-12-18T16:20:00Z~2'
    fakeApi({
      [FIRST]: [200, newsPage({ next })],
      [`${FIRST}&${new URLSearchParams({ before: next })}`]: [
        200,
        newsPage({ headlines: [headline(1, { received_at: '2026-12-17T10:00:00Z' })] }),
      ],
    })
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Load older' }))
    expect(await screen.findByText('Invented headline 1')).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(6)
    expect(screen.queryByRole('button', { name: 'Load older' })).toBeNull()
  })

  it('names the sources in trouble, also with no headline', () => {
    show((c) =>
      seedNews(
        c,
        newsPage({
          headlines: [],
          sources: [
            { ...newsPage().sources[0]!, trouble: 'never_read', error: 'refused', read_at: null },
          ],
        }),
      ),
    )
    expect(screen.getByRole('list', { name: 'Sources in trouble' })).toHaveTextContent(
      'CoinDesk: could not be read yet (it refuses this server).',
    )
  })

  it('asks again each minute, not while hidden, at once on return, rarer with more pages', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const next = '2026-12-18T16:20:00Z~2'
    const all = fakeApi({
      [FIRST]: [200, newsPage({ next })],
      [`${FIRST}&${new URLSearchParams({ before: next })}`]: [
        200,
        newsPage({ headlines: [headline(1)] }),
      ],
    })
    const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
    // The tab's count asks too.
    const calls = () => all.filter((c) => c.path.startsWith('/news'))
    show()
    await screen.findByRole('button', { name: 'Load older' })
    await pass(60_000)
    expect(calls()).toHaveLength(2)

    act(() => focusManager.setFocused(false))
    await pass(300_000)
    expect(calls()).toHaveLength(2)
    act(() => focusManager.setFocused(true))
    await pass(1_000)
    expect(calls()).toHaveLength(3)

    await user.click(screen.getByRole('button', { name: 'Load older' }))
    await screen.findByText('Invented headline 1')
    expect(calls()).toHaveLength(4)
    await pass(90_000)
    expect(calls()).toHaveLength(4)
    await pass(35_000)
    expect(calls()).toHaveLength(6)
  })

  it('marks an edit found late on an entry that was not live as seen, not made, then', () => {
    const late = headline(1, { live: false, edited_at: '2026-12-21T14:40:00Z', versions: 2 })
    show((c) => seedNews(c, newsPage({ headlines: [late] })))
    const item = screen.getByRole('listitem')
    expect(within(item).getByText('Not received live')).toBeInTheDocument()
    expect(within(item).getByText(/^Edit seen \d\d:40$/)).toBeInTheDocument()
  })

  it('gives the year of a time in another year than the day it is listed under', async () => {
    const old = headline(1, {
      live: false,
      published_at: '2025-11-18T10:00:00Z',
      listed_at: '2025-11-18T10:00:00Z',
      received_at: '2026-12-21T09:30:00Z',
    })
    show((c) => seedNews(c, newsPage({ headlines: [old] })))
    expect(screen.getByRole('heading', { level: 2, name: 'Tue 18 Nov 2025' })).toBeInTheDocument()
    expect(screen.getByText(/^Published \d\d:00$/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    expect(screen.getByText(/^21 Dec 2026 \d\d:30$/)).toBeInTheDocument()
  })

  const NEXT = '2026-12-18T16:20:00Z~2'
  const OLDER = `${FIRST}&${new URLSearchParams({ before: NEXT })}`

  it('keeps the focus while older entries load, then gives it to the first of them', async () => {
    let answer: (response: [number, unknown]) => void = () => {}
    const all = fakeApi({
      [FIRST]: [200, newsPage({ next: NEXT })],
      [OLDER]: () => new Promise<[number, unknown]>((resolve) => (answer = resolve)),
    })
    // The tab's count asks too.
    const calls = () => all.filter((c) => c.path.startsWith('/news'))
    show()
    const button = await screen.findByRole('button', { name: 'Load older' })
    button.focus()
    await userEvent.keyboard('{Enter}')
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    expect(calls()).toHaveLength(2)
    await act(async () => answer([200, newsPage({ headlines: [headline(1)] })]))
    await waitFor(() => expect(screen.getByText('Invented headline 1').closest('li')).toHaveFocus())
    expect(screen.getByText('1 older headline loaded.')).toHaveAttribute('role', 'status')
  })

  it('says when older entries cannot be loaded, and leaves the button', async () => {
    fakeApi({ [FIRST]: [200, newsPage({ next: NEXT })], [OLDER]: [500, { detail: 'no' }] })
    show()
    const button = await screen.findByRole('button', { name: 'Load older' })
    await userEvent.click(button)
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load older headlines.')
    expect(button).toHaveFocus()
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
    expect(screen.queryByText(/Could not refresh/)).toBeNull()
  })

  it('says when a refresh fails, and keeps what it has', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let answers = 0
    fakeApi({
      [FIRST]: () => (answers++ === 0 ? [200, newsPage()] : [500, { detail: 'no' }]),
    })
    show()
    await screen.findByText(newsHeadlines.older.title, { exact: false })
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    expect(await screen.findByText(/^Could not refresh\. Shown as read at /)).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(5)
  })

  it('claims no connection once offline', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    fakeApi({})
    show((c) =>
      seedNews(c, newsPage({ fast_news: { state: 'connected', since: '2026-12-21T09:00:00Z' } })),
    )
    expect(screen.getByText(/connected\. Posts arrive/)).toBeInTheDocument()
    act(() => onlineManager.setOnline(false))
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    expect(screen.queryByText(/connected\. Posts arrive/)).toBeNull()
    expect(screen.getByText(/^Could not refresh\. Shown as read at/)).toBeInTheDocument()
  })

  it.each([
    ['not_in_use', 'Fast news is not in use, so its headlines are not collected.'],
    ['never_connected', 'Fast news has not been connected yet.'],
  ] as const)('says why a list of fast news alone is empty (%s)', (state, words) => {
    const filter = { topic: null, source: 'tree' as const }
    render(
      <Providers
        path="/news"
        seed={(c) =>
          seedNews(c, newsPage({ headlines: [], fast_news: { state, since: null } }), { filter })
        }
      >
        <NewsScreen initialFilter={filter} />
      </Providers>,
    )
    expect(screen.getByText(words, { exact: false })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show all' })).toBeInTheDocument()
  })
})
