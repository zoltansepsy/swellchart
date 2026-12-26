import preview from '../../.storybook/preview'
import { Fold } from './Fold'

const meta = preview.meta({
  title: 'Words/Fold',
  component: Fold,
  tags: ['autodocs'],
  args: {
    id: 'story-fold',
    title: 'Targets 2 and 3',
    summary: '104,600.0 and 109,900.0',
    children: <p className="text-sm">104,600.0 and 109,900.0</p>,
  },
})

export const Open = meta.story({})
export const Closed = meta.story({ args: { id: 'story-fold-closed', pro: 'closed' } })
export const WithHint = meta.story({
  args: { id: 'story-fold-hint', title: 'Risk ruler', term: 'ruler', pro: 'closed' },
})
