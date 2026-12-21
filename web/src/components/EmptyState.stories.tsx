import { Layers } from 'lucide-react'

import preview from '../../.storybook/preview'
import { EmptyState } from './EmptyState'
import { Button } from './ui/button'

const meta = preview.meta({
  title: 'States/EmptyState',
  component: EmptyState,
  tags: ['autodocs'],
  args: {
    icon: Layers,
    title: 'No gaps yet',
    children: 'The CME gap ledger arrives with M2.',
  },
})

export const Default = meta.story({})
export const WithAction = meta.story({
  args: { action: <Button variant="outline">Open settings</Button> },
})
export const Compact = meta.story({ args: { compact: true } })
