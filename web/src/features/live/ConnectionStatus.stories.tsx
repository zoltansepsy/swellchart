import preview from '../../../.storybook/preview'
import { ConnectionIndicator } from './ConnectionStatus'

const meta = preview.meta({
  title: 'Live/ConnectionStatus',
  component: ConnectionIndicator,
  tags: ['autodocs'],
  args: { status: 'live' },
})

export const Live = meta.story({})
export const Compact = meta.story({ args: { compact: true } })
export const AllStatuses = meta.story({
  render: () => (
    <div className="flex gap-6">
      {(['live', 'connecting', 'reconnecting', 'offline'] as const).map((status) => (
        <ConnectionIndicator key={status} status={status} />
      ))}
    </div>
  ),
})
