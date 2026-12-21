import preview from '../../.storybook/preview'
import { BottomSheet } from './BottomSheet'

const meta = preview.meta({
  title: 'Components/BottomSheet',
  component: BottomSheet,
  parameters: { layout: 'fullscreen' },
  args: {
    open: true,
    onOpenChange: () => {},
    title: 'Trade plan',
    description: 'Details of the selected plan',
    children: (
      <p className="px-4 text-sm text-muted-foreground">
        Entry, stop and targets of the selected plan arrive with M6.
      </p>
    ),
  },
})

export const Half = meta.story({})
export const Full = meta.story({ args: { initialSnap: 1 } })
