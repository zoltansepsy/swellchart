import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { folded, foldWords, type Entry } from '@/features/news/fold'
import { NewsScreen, SCREEN_LIMIT } from '@/features/news/NewsScreen'
import { fastNewsNote, saidBy, shortened } from '@/features/news/text'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { busyHeadlines, headline, newsPage, post, seedNews } from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: () => Promise.resolve({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const run = (from: number, to: number) =>
  Array.from({ length: from - to + 1 }, (_, i) => post(from - i, `acc${(from - i) % 4}`, '14:00'))
const shape = (entries: Entry[]) =>
  entries.map((e) => (e.type === 'row' ? e.headline.id : e.posts.map((p) => p.id)))

describe('folding', () => {
  it('leaves the newest of three or more posts in a row, and never folds two', () => {
    expect(shape(folded(run(3, 1)))).toEqual([3, [2, 1]])
    expect(shape(folded(run(2, 1)))).toEqual([2, 1])
    expect(shape(folded([]))).toEqual([])
  })

  it('never folds an official post, a hack, or anything that is not a post', () => {
    const list = [
      ...run(9, 7),
      post(6, 'agency', '14:00', { official: true }),
      ...run(5, 3),
      post(2, 'acc', '14:00', { topic: 'hack_outage' }),
      headline(1),
    ]
    expect(shape(folded(list))).toEqual([9, [8, 7], 6, 5, [4, 3], 2, 1])
    expect(shape(folded(busyHeadlines))).toEqual([30, [29, 28, 27], 26, 25, 24, 23, 22, 21])
  })

  it('says "at least" only for the run at the end that goes on', () => {
    const [, first, , last] = folded([...run(8, 6), headline(5), ...run(4, 2)], {
      goesOn: true,
    })
    expect(first).toMatchObject({ more: false })
    expect(last).toMatchObject({ type: 'row' })
    const end = folded(run(3, 1), { goesOn: true })[1]!
    expect(end).toMatchObject({ more: true })
    if (end.type !== 'fold') throw new Error('no fold')
    expect(foldWords(end.posts, true)).toMatch(/^At least 2 more posts, \d\d:00 · @acc2, @acc1$/)
  })

  it('names three accounts and counts the others', () => {
    const posts = ['a', 'b', 'a', 'c', 'd', 'e'].map((h, i) => post(i, h, `14:0${5 - i}`))
    expect(foldWords(posts, false)).toMatch(
      /^6 more posts, \d\d:00–\d\d:05 · @a, @b, @c and 2 more$/,
    )
  })
})

describe('the words', () => {
  it('cut a long text at a word, or else by characters', () => {
    expect(shortened('a'.repeat(200))).toBeNull()
    expect(shortened(`${'word '.repeat(50)}`)).toBe(`${'word '.repeat(31)}word…`)
    expect(shortened('x'.repeat(250))).toBe(`${'x'.repeat(160)}…`)
    // Never half of a character that takes two units.
    expect(shortened(`${'x'.repeat(159)}😀${'y'.repeat(100)}`)).toBe(`${'x'.repeat(159)}…`)
  })

  it('say who it is', () => {
    const tree = (name: string, kind: 'post' | 'notice' | 'article' | 'government') =>
      saidBy(headline(1, { source: 'tree', name, kind, handle: kind === 'post' ? 'acc' : null }))
    expect(tree('Tree News', 'post')).toBe('Post by @acc')
    expect(tree('Binance', 'notice')).toBe('Notice from Binance')
    expect(tree('example.com', 'article')).toBe('Article on example.com')
    expect(tree('example.gov', 'government')).toBe('Government page · example.gov')
    expect(tree('US government release, via Tree News', 'government')).toBe(
      'US government release, via Tree News',
    )
    expect(saidBy(headline(1, { source: 'fed', kind: 'government' }))).toBe('Federal Reserve')
  })

  it('say a break, and nothing of a source that is not in use', () => {
    const now = new Date('2026-12-21T15:00:00Z')
    const since = '2026-12-21T14:02:00Z'
    expect(fastNewsNote({ state: 'lost', since }, now)).toMatchObject({ broken: true })
    expect(fastNewsNote({ state: 'lost', since: null }, now)!.text).toBe(
      'connection lost. Headlines may be missing.',
    )
    expect(fastNewsNote({ state: 'silent', since }, now)!.text).toMatch(/nothing has arrived since/)
    expect(fastNewsNote({ state: 'not_allowed', since: null }, now)!.broken).toBe(true)
    expect(fastNewsNote({ state: 'connected', since }, now)!.broken).toBe(false)
    expect(fastNewsNote({ state: 'not_in_use', since: null }, now)).toBeNull()
    expect(fastNewsNote({ state: 'never_connected', since: null }, now)).toBeNull()
    expect(fastNewsNote(undefined, now)).toBeNull()
  })
})

const FIRST = `GET /news?all_sources=true&limit=${SCREEN_LIMIT}`
const show = (seed?: Parameters<typeof Providers>[0]['seed']) =>
  render(
    <Providers path="/news" seed={seed}>
      <NewsScreen />
    </Providers>,
  )
const foldButton = () => screen.getByRole('button', { name: /more posts/ })

describe('the list with posts', () => {
  it('opens and closes a fold by keyboard, as a button with its state', async () => {
    show((c) => seedNews(c, newsPage({ headlines: busyHeadlines })))
    expect(screen.queryByText('Invented: a hearing moves to next week')).toBeNull()
    const button = foldButton()
    expect(button).toHaveAttribute('aria-expanded', 'false')
    button.focus()
    await userEvent.keyboard('{Enter}')
    expect(button).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Invented: a hearing moves to next week')).toBeInTheDocument()
    await userEvent.keyboard(' ')
    expect(screen.queryByText('Invented: a hearing moves to next week')).toBeNull()
  })

  it('keeps a fold open, and an opened row in sight, when newer posts arrive', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const before = [post(5, 'five', '14:05'), ...run(4, 2)]
    const after = [post(7, 'seven', '14:07'), post(6, 'six', '14:06'), ...before]
    let answers = 0
    fakeApi({
      [FIRST]: () => [200, newsPage({ headlines: answers++ === 0 ? before : after })],
    })
    show()
    const first = await screen.findByText('Invented post 5')
    // The reader opens the newest post's details.
    await user.click(within(first.closest('li')!).getByRole('button', { name: 'Details' }))
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    // Post 7 stands now; the line that took post 5 is open, its details still shown.
    expect(await screen.findByText('Invented post 7')).toBeInTheDocument()
    expect(foldButton()).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Published')).toBeInTheDocument()
  })

  it('folds over the loaded pages together, and says "at least" until the end', async () => {
    const next = '2026-12-21T14:00:00Z~4'
    fakeApi({
      [FIRST]: [200, newsPage({ headlines: run(6, 4), next, continues_with_post: true })],
      [`${FIRST}&${new URLSearchParams({ before: next })}`]: [
        200,
        newsPage({ headlines: run(3, 1) }),
      ],
    })
    show()
    await screen.findByRole('button', { name: /^At least 2 more posts/ })
    await userEvent.click(screen.getByRole('button', { name: 'Load older' }))
    const whole = await screen.findByRole('button', { name: /^5 more posts/ })
    // The focus goes to the line that holds the first of the older ones.
    expect(whole).toHaveFocus()
  })

  it('shows every post under "Posts only", as the server gives them', async () => {
    const calls = fakeApi({
      [FIRST]: [200, newsPage({ headlines: run(4, 1) })],
      [`${FIRST.replace('&limit', '&posts=only&limit')}`]: [
        200,
        newsPage({ headlines: run(4, 1) }),
      ],
    })
    show()
    await screen.findByRole('button', { name: /more posts/ })
    await userEvent.click(screen.getByRole('radio', { name: 'Posts only' }))
    await screen.findByText('Invented post 1')
    expect(screen.queryByRole('button', { name: /more posts/ })).toBeNull()
    expect(calls.at(-1)!.path).toContain('posts=only')
    // The pressed one again changes nothing.
    await userEvent.click(screen.getByRole('radio', { name: 'Posts only' }))
    expect(screen.getByRole('radio', { name: 'Posts only' })).toBeChecked()
  })

  it('names the filters that leave nothing', async () => {
    fakeApi({
      [FIRST]: [200, newsPage({ headlines: [] })],
      [`${FIRST.replace('&limit', '&posts=without&limit')}`]: [200, newsPage({ headlines: [] })],
    })
    show()
    await screen.findByRole('heading', { name: 'No headlines yet' })
    await userEvent.click(screen.getByRole('radio', { name: 'Without posts' }))
    expect(await screen.findByText('On: Without posts.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show all' })).toBeInTheDocument()
  })

  it('shows the start of a long post, and all of it on request', async () => {
    const title = `Invented ${'words that go on '.repeat(16)}to the end`
    show((c) =>
      seedNews(c, newsPage({ headlines: [post(1, 'acc', '14:00', { title }), headline(2)] })),
    )
    const button = screen.getByRole('button', { name: 'Show all' })
    expect(screen.queryByText(title)).toBeNull()
    await userEvent.click(button)
    expect(screen.getByText(title)).toBeInTheDocument()
    expect(button).toHaveTextContent('Show less')
  })

  it('shows what an older server gives', () => {
    const old = headline(1)
    delete old.kind
    delete old.handle
    delete old.official
    const page = newsPage({ headlines: [old] })
    delete page.fast_news
    delete page.continues_with_post
    show((c) => seedNews(c, page))
    expect(screen.getByText('CoinDesk')).toBeInTheDocument()
    expect(screen.queryByText('Fast news')).toBeNull()
  })
})
