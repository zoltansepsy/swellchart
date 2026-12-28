import type { QueryClient } from '@tanstack/react-query'

import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { copilotKeys } from '@/features/copilot/panel/api'
import { scenarioKeys } from '@/features/scenarios/api'
import { capText, LOST_CONTACT } from '@/features/copilot/panel/failures'
import { ApiError } from '@/lib/api'
import { prefillFor } from '@/lib/copilot'
import {
  fixtureConversation,
  fixtureMessage,
  fixtureReply,
  fixtureUsage,
  incompleteReply,
  refusedReply,
  REPLY_TEXT,
  seedCopilot,
  strippedReply,
} from '@/test/copilotFixtures'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { fixtureGap } from '@/test/gapFixtures'
import { fixtureDetail, fixtureScenarios } from '@/test/scenarioFixtures'
import { Providers } from '@/test/Providers'
import { seedError, seedPending } from '@/test/seed'
import { useCopilot, type Failure, type Turn } from '@/stores/copilot'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

/** The fixed clock of the screenshots. */
const NOW = Date.parse('2026-12-21T15:00:00Z')
const QUESTION = fixtureMessage().content
const TOPIC = {
  kind: 'scenario' as const,
  id: 'btc-1d-000001',
  title: 'Impulse up (1d)',
}

/** A fresh app with the copilot open; on a stored conversation when `chat` is given. */
function open({ chat, more }: { chat?: string; more?: () => void } = {}) {
  return () => {
    resetStores()
    useUi.setState({ timeframe: '1d', copilotOpen: true })
    useCopilot.getState().claim('user-1')
    if (chat) useCopilot.setState({ active: chat })
    more?.()
  }
}

const turn = (over: Partial<Turn> = {}): Turn => ({
  key: 'k1',
  message: QUESTION,
  topic: null,
  askedAt: NOW - 42_000,
  screen: { timeframe: '1d' },
  mayCount: false,
  mayHaveArrived: false,
  settleUntil: 0,
  state: 'waiting',
  failure: null,
  ...over,
})

/** A new chat whose question is in this state. */
const pending = (over: Partial<Turn>) =>
  open({ more: () => useCopilot.setState({ turns: { 'new-1': turn(over) } }) })

const failed = (failure: Failure) => pending({ state: 'failed', failure })

function Frame({ seed = seedCopilot }: { seed?: (client: QueryClient) => void }) {
  return (
    <Providers seed={seed}>
      {/* The panel's own width on desktop. */}
      <div className="relative h-dvh w-112 overflow-hidden">
        <CopilotDrawer mode="desktop" />
      </div>
    </Providers>
  )
}

/** What the reply cites, so that its chips go by their names. */
function seedCited(client: QueryClient) {
  for (const id of [4512, 4520]) {
    const formed_at = id === 4512 ? '2026-12-12T22:00:00Z' : '2026-12-17T22:00:00Z'
    client.setQueryData(['citation-name', 'gap', String(id)], fixtureGap({ id, formed_at }))
  }
  const count = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })[0]!
  client.setQueryData(scenarioKeys.detail('btc-1d-000001'), fixtureDetail({ ...count, rank: 1 }))
}

const withReply =
  (reply = fixtureReply()) =>
  (client: QueryClient) => {
    seedCopilot(client, { messages: [fixtureMessage(), reply] })
    seedCited(client)
  }

const meta = preview.meta({
  title: 'Copilot/Panel',
  component: CopilotDrawer,
  // The desktop panel: a phone shows the sheet instead.
  tags: ['desktop-only'],
  parameters: { layout: 'fullscreen' },
  beforeEach: open(),
})

export const NewChat = meta.story({ render: () => <Frame /> })

export const Explain = meta.story({
  beforeEach: open({
    more: () =>
      useCopilot.setState({
        drafts: {
          'new-1': { text: prefillFor('scenario'), prefill: prefillFor('scenario'), topic: TOPIC },
        },
      }),
  }),
  render: () => <Frame />,
})

export const Conversation = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => <Frame seed={withReply()} />,
})

export const NumbersRemoved = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => <Frame seed={withReply(strippedReply)} />,
})

export const Refused = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => <Frame seed={withReply(refusedReply)} />,
})

export const Incomplete = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => <Frame seed={withReply(incompleteReply)} />,
})

const longReply = fixtureReply({
  content: `${REPLY_TEXT}\n\n\`\`\`\n${'entry 103.8  stop 99.9  target 113.8 '.repeat(3)}\n\`\`\`\n\n${REPLY_TEXT}`,
})

export const LongAnswer = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => <Frame seed={withReply(longReply)} />,
})

/** The phone's sheet with a long answer and a table: the 390 px pictures and text check. */
export const PhoneAnswer = meta.story({
  tags: ['!desktop-only'],
  beforeEach: open({ chat: '17' }),
  render: () => (
    <Providers seed={withReply(longReply)}>
      <CopilotDrawer mode="phone" />
    </Providers>
  ),
})

export const Waiting = meta.story({
  beforeEach: pending({ topic: TOPIC }),
  render: () => <Frame />,
})

export const Checking = meta.story({
  beforeEach: pending({ state: 'checking' }),
  render: () => <Frame />,
  play: async ({ canvas }) => {
    await canvas.findByText(LOST_CONTACT)
  },
})

export const CapReached = meta.story({
  beforeEach: failed({
    kind: 'cap',
    message: capText(50, '2026-12-22T00:00:00Z'),
    retry: false,
  }),
  render: () => (
    <Frame seed={(c) => seedCopilot(c, { usage: fixtureUsage({ used: 50, remaining: 0 }) })} />
  ),
})

export const NotConfigured = meta.story({
  beforeEach: failed({
    kind: 'unconfigured',
    message: 'The copilot is not configured on this server.',
    retry: false,
  }),
  render: () => <Frame />,
})

export const Offline = meta.story({
  beforeEach: failed({
    kind: 'offline',
    message: 'The API did not answer. Check your connection and try again.',
    retry: true,
  }),
  render: () => <Frame />,
})

export const CitationNotFound = meta.story({
  beforeEach: () => {
    open({ chat: '17' })()
    // The API has no such gap.
    const real = window.fetch
    window.fetch = () => Promise.resolve(Response.json({ gaps: [], total: 0 }))
    return () => {
      window.fetch = real
    }
  },
  render: () => (
    <Frame seed={withReply(fixtureReply({ content: 'The gap below is unfilled [gap 4999].' }))} />
  ),
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole('button', { name: /show on the chart/ }))
    await canvas.findByText(/This gap was not found/)
  },
})

const list = [
  fixtureConversation(),
  fixtureConversation({
    id: 12,
    title: 'Summarise all timeframes in five lines.',
    updated_at: '2026-12-21T09:12:00Z',
  }),
  fixtureConversation({
    id: 4,
    title: 'Which open CME gaps sit inside a target zone?',
    updated_at: '2026-12-18T16:30:00Z',
  }),
]

export const Conversations = meta.story({
  beforeEach: open({
    more: () => useCopilot.setState({ view: 'list', active: '17', unread: ['12'] }),
  }),
  render: () => <Frame seed={(c) => seedCopilot(c, { conversations: list })} />,
})

export const ConversationsEmpty = meta.story({
  beforeEach: open({ more: () => useCopilot.setState({ view: 'list' }) }),
  render: () => <Frame seed={(c) => seedCopilot(c, { conversations: [] })} />,
})

export const DeleteConfirm = meta.story({
  beforeEach: open({ more: () => useCopilot.setState({ view: 'list' }) }),
  render: () => <Frame seed={(c) => seedCopilot(c, { conversations: list })} />,
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(
      await canvas.findByRole('button', { name: /^Delete conversation: Summarise/ }),
    )
    await canvas.findByText('Delete this conversation?')
  },
})

export const Loading = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => (
    <Frame
      seed={(c) => {
        seedCopilot(c)
        seedPending(c, copilotKeys.conversation(17))
      }}
    />
  ),
})

export const LoadError = meta.story({
  beforeEach: open({ chat: '17' }),
  render: () => (
    <Frame
      seed={(c) => {
        seedCopilot(c)
        seedError(
          c,
          copilotKeys.conversation(17),
          new ApiError(500, 'The database did not answer.'),
        )
      }}
    />
  ),
})
