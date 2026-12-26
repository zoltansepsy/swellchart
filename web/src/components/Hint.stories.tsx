import { useState } from 'react'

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
/** A card does not stay over other content once its ? has scrolled out of the pane. */
export const InAScrollingPane = meta.story({
  render: (args) => (
    <div data-testid="pane" className="h-40 w-80 overflow-y-auto border p-4 text-sm">
      <div className="h-24" />
      <Hint {...args} />
      <div className="h-96" />
    </div>
  ),
})
export const WithoutValue = meta.story({ args: { term: 'cme-gap', children: undefined } })

function Row(args: React.ComponentProps<typeof Hint>) {
  const [presses, setPresses] = useState(0)
  return (
    <div className="border p-4 text-sm" onClick={() => setPresses((n) => n + 1)}>
      <Hint {...args} /> <span data-testid="presses">Row pressed {presses} times</span>
    </div>
  )
}

/** Asking about a label never presses the row that holds it. */
export const InAPressableRow = meta.story({ render: (args) => <Row {...args} /> })
