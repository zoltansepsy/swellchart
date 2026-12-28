import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { ChartStory, type ChartStoryProps } from '@/test/ChartHarness'
import { instruments } from '@/test/fixtures'

const NO_COUNTS: ChartScenarios = {
  status: 'success',
  error: null,
  retry: () => {},
  all: [],
  top: [],
  shown: [],
  highlighted: null,
  extra: null,
  select: () => {},
}

/**
 * The chart as a phone shows it, for stories: the rows around it, nothing over it, and the phone's
 * price scale.
 */
export function PhoneChartStory({
  instrument = instruments[0]!,
  scenarios = NO_COUNTS,
  overlays,
  ...chart
}: ChartStoryProps & { scenarios?: ChartScenarios }) {
  return (
    <div className="h-dvh">
      <PhoneLayout
        instrument={instrument.key}
        chart={(slots) => (
          <ChartStory
            {...chart}
            instrument={instrument}
            bare
            fill
            overlays={
              <>
                {overlays}
                <PhoneRows
                  slots={slots}
                  instrument={instrument}
                  scenarios={scenarios}
                  stream="live"
                />
              </>
            }
          />
        )}
      />
    </div>
  )
}
