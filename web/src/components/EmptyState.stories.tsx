import { Layers } from 'lucide-react'

import preview from '../../.storybook/preview'
import { EmptyState } from './EmptyState'

const meta = preview.meta({
  title: 'Components/EmptyState',
  component: EmptyState,
  tags: ['autodocs'],
  args: {
    icon: Layers,
    title: 'No gaps yet',
    children: 'The CME gap ledger arrives with M2.',
  },
})

export const Default = meta.story({})
