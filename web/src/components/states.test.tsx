import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Layers } from 'lucide-react'
import { describe, expect, it, vi } from 'vitest'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { QueryStates } from '@/components/QueryStates'
import { ApiError } from '@/lib/api'

describe('ErrorState', () => {
  it('is an alert with the error in words and a retry', async () => {
    const onRetry = vi.fn()
    render(<ErrorState error={new ApiError(501, 'Arrives with M1')} onRetry={onRetry} />)
    expect(screen.getByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Not built yet' })).toBeInTheDocument()
    expect(screen.getByText('Arrives with M1')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('disables retry while retrying', () => {
    render(<ErrorState error={new Error('x')} onRetry={() => {}} retrying />)
    expect(screen.getByRole('button', { name: 'Try again' })).toBeDisabled()
  })

  it('has no button without onRetry', () => {
    render(<ErrorState title="Custom" />)
    expect(screen.getByRole('heading', { name: 'Custom' })).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })
})

describe('EmptyState', () => {
  it('renders an action', () => {
    render(
      <EmptyState icon={Layers} title="Nothing" action={<button type="button">Do it</button>}>
        Explanation
      </EmptyState>,
    )
    expect(screen.getByRole('button', { name: 'Do it' })).toBeInTheDocument()
    expect(screen.getByText('Explanation')).toBeInTheDocument()
  })
})

type Q = Parameters<typeof QueryStates<string[]>>[0]['query']
const base = { data: undefined, error: null, isPending: false, isError: false, isFetching: false }
const q = (partial: Partial<Q>): Q => ({ ...base, refetch: vi.fn(), ...partial }) as Q

function show(query: Q) {
  render(
    <QueryStates query={query} label="gaps" empty={<p>Empty!</p>}>
      {(rows) => <p>{rows.join(',')}</p>}
    </QueryStates>,
  )
}

describe('QueryStates', () => {
  it('shows a skeleton while pending', () => {
    show(q({ isPending: true }))
    expect(screen.getByRole('status', { name: 'Loading gaps' })).toBeInTheDocument()
  })

  it('shows the error with a retry that refetches', async () => {
    const query = q({ isError: true, error: new ApiError(500, 'Boom') })
    show(query)
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(query.refetch).toHaveBeenCalled()
  })

  it('shows the empty state', () => {
    show(q({ data: [] }))
    expect(screen.getByText('Empty!')).toBeInTheDocument()
  })

  it('shows the data', () => {
    show(q({ data: ['a', 'b'] }))
    expect(screen.getByText('a,b')).toBeInTheDocument()
  })

  it('keeps the data when a background refetch failed', () => {
    show(q({ data: ['a'], isError: true, error: new Error('x') }))
    expect(screen.getByText('a')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
