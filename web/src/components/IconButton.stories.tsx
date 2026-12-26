import { Bell, Search } from 'lucide-react'

import preview from '../../.storybook/preview'
import { IconButton } from './IconButton'

const meta = preview.meta({
  title: 'Words/IconButton',
  component: IconButton,
  tags: ['autodocs'],
  args: { label: 'Search', shortcut: 'Ctrl K', children: <Search /> },
})

export const Default = meta.story({})
export const WithoutKey = meta.story({
  args: { label: 'Notifications', shortcut: undefined, children: <Bell /> },
})
