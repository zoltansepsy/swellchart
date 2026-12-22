import { History, LayoutGrid } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { useUi } from '@/stores/ui'

/** The single chart's legend buttons: the 2 × 2 grid (desktop only) and Replay (every layout). */
export function ChartModeButtons({ instrument }: { instrument: string }) {
  const layoutMode = useUi((s) => s.layoutMode)
  const setChartLayout = useUi((s) => s.setChartLayout)
  return (
    <span className="inline-flex gap-1">
      {layoutMode === 'desktop' && (
        <Button
          variant="outline"
          size="xs"
          aria-pressed={false}
          onClick={() => setChartLayout('grid')}
        >
          <LayoutGrid aria-hidden />2 × 2
        </Button>
      )}
      <Button
        variant="outline"
        size="xs"
        onClick={() => useReplay.getState().start(instrument, Date.now() / 1000)}
      >
        <History aria-hidden />
        Replay
      </Button>
    </span>
  )
}
