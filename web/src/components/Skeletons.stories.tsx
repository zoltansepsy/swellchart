import preview from '../../.storybook/preview'
import { CardSkeleton, ChartSkeleton, ListSkeleton, TableSkeleton } from './Skeletons'

const meta = preview.meta({ title: 'States/Skeletons', tags: ['autodocs'] })

export const All = meta.story({
  render: () => (
    <div className="grid gap-4 md:grid-cols-2">
      <div className="rounded-lg border">
        <ListSkeleton />
      </div>
      <div className="rounded-lg border">
        <TableSkeleton />
      </div>
      <CardSkeleton />
      <div className="h-56 rounded-lg border">
        <ChartSkeleton />
      </div>
    </div>
  ),
})
export const List = meta.story({ render: () => <ListSkeleton /> })
export const Table = meta.story({ render: () => <TableSkeleton /> })
export const Card = meta.story({ render: () => <CardSkeleton /> })
export const Chart = meta.story({
  render: () => (
    <div className="h-72">
      <ChartSkeleton />
    </div>
  ),
})
