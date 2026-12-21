import { Layers } from 'lucide-react'

import { ApiError } from '@/lib/api'
import preview from '../../.storybook/preview'
import { EmptyState } from './EmptyState'
import { QueryStates } from './QueryStates'

type Query = Parameters<typeof QueryStates<string[]>>[0]['query']

const base = { isPending: false, isError: false, isFetching: false, refetch: () => {} }
const query = (partial: Partial<Query>) =>
  ({ ...base, data: undefined, error: null, ...partial }) as Query

function Demo({ q }: { q: Query }) {
  return (
    <div className="max-w-sm rounded-lg border">
      <QueryStates
        query={q}
        label="gaps"
        empty={<EmptyState compact icon={Layers} title="No gaps yet" />}
      >
        {(rows) => (
          <ul className="p-3 text-sm">
            {rows.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        )}
      </QueryStates>
    </div>
  )
}

const meta = preview.meta({ title: 'States/QueryStates', tags: ['autodocs'] })

export const Loading = meta.story({ render: () => <Demo q={query({ isPending: true })} /> })
export const Error = meta.story({
  render: () => <Demo q={query({ isError: true, error: new ApiError(500, 'Boom') })} />,
})
export const Empty = meta.story({ render: () => <Demo q={query({ data: [] })} /> })
export const Data = meta.story({
  render: () => <Demo q={query({ data: ['CME gap 96,150', 'FVG 101,300'] })} />,
})
