import type { QueryClient } from '@tanstack/react-query'

import { MultiTimeframeGrid } from '@/features/mtf/MultiTimeframeGrid'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { instruments, resetStores } from '@/test/fixtures'
import { MTF_INSTRUMENT, seedMtf } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const CME = instruments.find((i) => i.key === MTF_INSTRUMENT)!

type Seed = Parameters<typeof seedMtf>[1]

function Grid({ seed }: { seed?: Seed }) {
  return (
    <Providers path="/chart" seed={(client: QueryClient) => seedMtf(client, seed)}>
      <div className="h-dvh">
        <MultiTimeframeGrid instrument={CME} />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Chart/Timeframe grid',
  // The 2 × 2 grid is on the desktop layout only: there is no phone width to check.
  tags: ['desktop-only'],
  component: MultiTimeframeGrid,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useReplay.getState().exit()
    useUi.setState({
      instrument: MTF_INSTRUMENT,
      timeframe: '1d',
      layoutMode: 'desktop',
      chartLayout: 'grid',
    })
  },
})

/** 1w, 1d, 4h and 1h of one instrument, the top 1d count's tree highlighted in all four, one conflict. */
export const Default = meta.story({ render: () => <Grid /> })

/** A 4h count selected: its tree is the highlighted one, and it is selected in the legend. */
export const SelectedTree = meta.story({
  beforeEach: () => {
    useUi.getState().select({ kind: 'scenario', id: 'scn-4h-2' })
  },
  render: () => <Grid seed={{ selected: 'scn-4h-2' }} />,
})

export const NoConflicts = meta.story({ render: () => <Grid seed={{ conflicts: 0 }} /> })

/** Three conflicts: the banner names the first and counts the rest. */
export const ThreeConflicts = meta.story({ render: () => <Grid seed={{ conflicts: 3 }} /> })

/** The analysis is still on its way: the charts are drawn, the counts and the banner wait. */
export const Loading = meta.story({ render: () => <Grid seed={{ summaryState: 'pending' }} /> })

export const AnalysisError = meta.story({ render: () => <Grid seed={{ summaryState: 'error' }} /> })

/** An instrument the engine does not analyse: four plain charts and a note. */
export const NotAnalysed = meta.story({ render: () => <Grid seed={{ analysed: false }} /> })

/** Counts switched off: four plain charts and no analysis request. */
export const CountsOff = meta.story({
  beforeEach: () => {
    useUi.setState({ showScenarios: false })
  },
  render: () => <Grid />,
})
