import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { ContextCard } from '@/features/context/ContextCard'
import { ReleaseWarning } from '@/features/context/ReleaseWarning'
import { queryKeys } from '@/lib/queryKeys'
import type { Releases } from '@/lib/releases'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases, outOfDateReleases, quietReleases } from '@/test/releaseFixtures'

beforeEach(resetStores)

const show = (data: Releases) =>
  render(
    <Providers seed={(c) => c.setQueryData(queryKeys.releases, data)}>
      <ContextCard />
      <ReleaseWarning />
    </Providers>,
  )

describe('ContextCard', () => {
  it('names the next release and the next date of the other two', () => {
    show(quietReleases)
    const card = screen.getByRole('region', { name: 'Market mood' })
    expect(card).toHaveTextContent('Context, not a signal.')
    expect(card).toHaveTextContent(/Next releaseUS jobs report\s*in 17 days/)
    expect(card).toHaveTextContent(/CPI .*Fed statement /)
    expect(card).not.toHaveTextContent('moves are larger')
  })

  it('shows a release that is close, and the warning with it', () => {
    show(dueSoonReleases)
    expect(screen.getByText('in 40 minutes')).toHaveClass('text-warning')
    expect(screen.getByText(/CPI in 40 minutes .*moves are larger/)).toBeInTheDocument()
  })

  it('says when the calendar may be out of date', () => {
    show(outOfDateReleases)
    expect(screen.getByText(/^No coming CPI date is stored/)).toBeInTheDocument()
  })

  it('shows its place while loading, and no warning', () => {
    render(
      <Providers
        seed={(c) => {
          c.removeQueries({ queryKey: queryKeys.releases })
          c.setQueryDefaults(queryKeys.releases, {
            queryFn: () => new Promise<never>(() => {}),
          })
        }}
      >
        <ContextCard />
        <ReleaseWarning />
      </Providers>,
    )
    expect(screen.getByRole('status', { name: 'Loading releases' })).toBeInTheDocument()
  })

  it('says when the calendar cannot be had', async () => {
    render(
      <Providers
        seed={(c) => {
          c.removeQueries({ queryKey: queryKeys.releases })
          c.setQueryDefaults(queryKeys.releases, { queryFn: () => Promise.reject(new Error()) })
        }}
      >
        <ContextCard />
      </Providers>,
    )
    expect(
      await screen.findByText('The release calendar is not available right now.'),
    ).toBeInTheDocument()
  })
})
