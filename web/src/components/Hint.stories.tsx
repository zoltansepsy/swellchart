import preview from '../../.storybook/preview'
import { Hint } from './Hint'

const meta = preview.meta({
  title: 'Words/Hint',
  component: Hint,
  tags: ['autodocs'],
  args: { term: 'invalid', children: 'Invalid below', live: 'Level 84,591.76 · 3.3% ↓' },
  render: (args) => (
    <div className="text-sm">
      <Hint {...args} />
    </div>
  ),
})

export const Default = meta.story({})
export const WithoutValue = meta.story({ args: { term: 'cme-gap', children: undefined } })
