import { Bot } from 'lucide-react'

import preview from '../../../.storybook/preview'
import { Button } from './button'

const meta = preview.meta({
  title: 'UI/Button',
  component: Button,
  tags: ['autodocs'],
  args: { children: 'Button' },
})

export const Default = meta.story({})
export const Secondary = meta.story({ args: { variant: 'secondary' } })
export const Outline = meta.story({ args: { variant: 'outline' } })
export const Ghost = meta.story({ args: { variant: 'ghost' } })
export const Destructive = meta.story({ args: { variant: 'destructive' } })
export const Icon = meta.story({
  args: { size: 'icon', 'aria-label': 'Open copilot', children: <Bot /> },
})
