import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { MOVES_LIMIT } from '@/features/news/moves/api'
import { todayCount } from '@/features/news/moves/days'
import {
  CONTEXT,
  moveSpan,
  NO_HEADLINE,
  NOT_CONNECTED,
  NOT_IN_USE,
  NOT_THE_CAUSE,
} from '@/features/news/moves/text'
import { NewsScreen } from '@/features/news/NewsScreen'
import { useUi } from '@/stores/ui'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { move, movesPage, sampleMoves, seedMoves } from '@/test/moveFixtures'
import { newsPage, seedNews } from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: () => Promise.resolve({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function show(path = '/news?tab=moves', page = movesPage()) {
  return render(
    <Providers
      path={path}
      seed={(c) => {
        seedMoves(c, page)
        seedNews(c, newsPage())
      }}
    >
      <NewsScreen />
    </Providers>,
  )
}

const lines = () => screen.getAllByRole('button', { name: /(Fell|Rose) / })

describe('Sudden moves', () => {
  it('counts today on the tab, and opens from the headlines', async () => {
    show('/news')
    const tab = screen.getByRole('tab', { name: 'Sudden moves · 3 today' })
    await userEvent.click(tab)
    expect(screen.getByRole('heading', { level: 2, name: 'Today · 3 moves' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Sat 19 Dec · 1 move' })).toBeVisible()
    expect(lines()).toHaveLength(4)
    expect(lines()[0]).toHaveTextContent('Fell 1.8% in 5 minutes')
    expect(lines()[0]).toHaveTextContent('to 109,689.9 · 3 headlines')
    expect(lines()[1]).toHaveTextContent('no headline found')
  })

  it('has no number on the tab, and says so, on a day with none', () => {
    show(undefined, movesPage([move(4, '2026-12-19T18:40:00Z', { direction: 'up', size: 0.014 })]))
    expect(screen.getByRole('tab', { name: 'Sudden moves' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'No sudden move today' })).toBeInTheDocument()
    expect(screen.getByText(/^The last one: Sat 19 Dec \d\d:40, rose 1\.4% in 5 minutes\.$/))
    expect(lines()).toHaveLength(1)
  })

  it('says when none is recorded at all', () => {
    show(undefined, movesPage([]))
    expect(screen.getByText('None is recorded yet.')).toBeInTheDocument()
  })

  it('opens a move in place with what was published around it', async () => {
    show()
    const [first] = lines()
    expect(first).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(first!)
    expect(first).toHaveAttribute('aria-expanded', 'true')
    const body = first!.closest('li')!
    expect(within(body).getByText('−1.8%')).toBeInTheDocument()
    expect(within(body).getByText('0.2%')).toBeInTheDocument()
    expect(within(body).getByText('Post by @example_reporter')).toBeInTheDocument()
    expect(within(body).getByText('Example Exchange')).toBeInTheDocument()
    expect(within(body).getByText('+2 with the same title')).toBeInTheDocument()
    expect(within(body).getByText(NOT_THE_CAUSE)).toBeInTheDocument()
    expect(within(body).queryByText(NOT_CONNECTED)).toBeNull()
    expect(within(body).getByRole('button', { name: 'Show all' })).toBeInTheDocument()
    await userEvent.click(first!)
    expect(first).toHaveAttribute('aria-expanded', 'false')
  })

  it.each([
    [1, NOT_CONNECTED, CONTEXT],
    [2, NOT_IN_USE, NOT_THE_CAUSE],
  ])('says in the words of the message what may be missing (%i)', async (at, missing, last) => {
    show()
    await userEvent.click(lines()[at]!)
    const body = lines()[at]!.closest('li')!
    expect(within(body).getByText(missing)).toBeInTheDocument()
    expect(within(body).getByText(last)).toBeInTheDocument()
    if (at === 1) expect(within(body).getByText(NO_HEADLINE)).toBeInTheDocument()
  })

  it('shows the market on the chart on 15m', async () => {
    useUi.getState().setTimeframe('1d')
    show()
    await userEvent.click(lines()[0]!)
    await userEvent.click(screen.getByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState().instrument).toBe('BTCUSDT@bybit-perp')
    expect(useUi.getState().timeframe).toBe('15m')
  })

  it('opens the move a link names', () => {
    show('/news?move=5')
    expect(screen.getByRole('tab', { name: /Sudden moves/ })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(lines().map((l) => l.getAttribute('aria-expanded'))).toEqual([
      'false',
      'false',
      'true',
      'false',
    ])
  })

  it('asks for a linked move older than the loaded ones', async () => {
    const calls = fakeApi({
      'GET /price-moves?limit=1&before=3': [200, movesPage([move(2, '2026-12-01T10:00:00Z')])],
    })
    show('/news?move=2')
    expect(
      await screen.findByRole('heading', { name: 'The move of the link · Tue 1 Dec' }),
    ).toBeInTheDocument()
    expect(calls).toHaveLength(1)
    expect(lines()[0]).toHaveAttribute('aria-expanded', 'true')
  })

  it('says that a linked move is gone', async () => {
    fakeApi({ 'GET /price-moves?limit=1&before=4': [200, movesPage([move(1)])] })
    show('/news?move=3')
    expect(await screen.findByText('This move is no longer here.')).toBeInTheDocument()
  })

  it.each(['', 'x', '-1', '1.5'])('says so for the link to "%s"', (id) => {
    show(`/news?move=${id}`)
    expect(screen.getByText('This move is no longer here.')).toBeInTheDocument()
  })

  it('shows older moves on request', async () => {
    fakeApi({
      [`GET /price-moves?limit=${MOVES_LIMIT}&before=4`]: [
        200,
        movesPage([move(3, '2026-12-18T09:00:00Z')]),
      ],
    })
    show(undefined, movesPage(sampleMoves, true))
    // The oldest day may go on: it has no count yet.
    expect(screen.getByRole('heading', { level: 2, name: 'Sat 19 Dec' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show more' }))
    expect(await screen.findByText('1 older move loaded.')).toBeInTheDocument()
    expect(lines()).toHaveLength(5)
    expect(screen.queryByRole('button', { name: 'Show more' })).toBeNull()
  })

  it('counts today in the member’s time zone, also just after midnight', () => {
    const now = new Date(2026, 11, 22, 0, 1)
    const before = move(1, new Date(2026, 11, 21, 23, 59).toISOString())
    const after = move(2, new Date(2026, 11, 22, 0, 0).toISOString())
    expect(todayCount([before], now, false)).toBeNull()
    expect(todayCount([after, before], now, true)).toBe('1')
    expect(todayCount([after], now, true)).toBe('1+')
    // It began the day before: the start says which.
    expect(moveSpan(after)).toBe('21 Dec 23:55–00:00')
  })
})
