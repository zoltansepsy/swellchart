import { ApiError } from '@/lib/api'
import preview from '../../.storybook/preview'
import { ErrorState } from './ErrorState'

const meta = preview.meta({
  title: 'States/ErrorState',
  component: ErrorState,
  tags: ['autodocs'],
  args: { error: new ApiError(500, 'The database did not answer.'), onRetry: () => {} },
})

export const Default = meta.story({})
export const NotBuiltYet = meta.story({
  args: { error: new ApiError(501, 'Not built yet: arrives with M1') },
})
export const Retrying = meta.story({ args: { retrying: true } })
export const Compact = meta.story({ args: { compact: true } })
