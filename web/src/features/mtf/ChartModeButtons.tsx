import { History, LayoutGrid } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { label } from '@/features/help/terms'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { useUi } from '@/stores/ui'

/** The single chart's buttons: the four charts (desktop only) and Replay (every layout). */
export function ChartModeButtons({ instrument }: { instrument: string }) {
  const layoutMode = useUi((s) => s.layoutMode)
  const setChartLayout = useUi((s) => s.setChartLayout)
  return (
    <span className="inline-flex gap-1">
      {layoutMode === 'desktop' && (
        <Button
          variant="outline"
          size="sm"
          aria-pressed={false}
          onClick={() => setChartLayout('grid')}
        >
          <LayoutGrid aria-hidden />
          {label('four-charts')}
        </Button>
      )}
      <Button
        variant="outline"
        size="sm"
        onClick={() => useReplay.getState().start(instrument, Date.now() / 1000)}
      >
        <History aria-hidden />
        Replay
      </Button>
    </span>
  )
}
