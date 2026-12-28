import { within } from 'storybook/test'

import { HelpHost } from '@/components/HelpHost'
import { useHelp } from '@/features/help/helpStore'
import type { TermKey } from '@/features/help/terms'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

/** The help panel as it opens over a screen. */
const open = (term: TermKey | null) => () => {
  resetStores()
  useHelp.setState({ ...useHelp.getInitialState(), open: true, term }, true)
}

const meta = preview.meta({
  title: 'Help/Panel',
  parameters: { layout: 'fullscreen' },
  render: () => (
    <Providers path="/chart">
      <HelpHost />
    </Providers>
  ),
})

export const Start = meta.story({ beforeEach: open(null) })
export const Word = meta.story({ beforeEach: open('reward-to-risk') })
export const Search = meta.story({
  beforeEach: open(null),
  play: async ({ canvasElement, userEvent }) => {
    // The panel is a portal: it stands beside the story's root.
    const panel = within(canvasElement.ownerDocument.body)
    await userEvent.type(await panel.findByRole('searchbox'), 'liq')
  },
})
