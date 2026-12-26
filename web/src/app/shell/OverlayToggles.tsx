import { Button } from '@/components/ui/button'
import { useAccountConnected } from '@/features/account/queries'
import { useChartList } from '@/features/chart/overlays/chartListStore'
import { useUi } from '@/stores/ui'

/**
 * Show or hide the gaps, the FVGs (shortcuts G and F), the wave counts, with a connected Bybit
 * account the positions, the road map, the trend filter's strip, the release and the news marks; and
 * switch the price scale to logarithmic.
 */
export function OverlayToggles() {
  const showGaps = useUi((s) => s.showGaps)
  const showFvgs = useUi((s) => s.showFvgs)
  const toggleGaps = useUi((s) => s.toggleGaps)
  const toggleFvgs = useUi((s) => s.toggleFvgs)
  const showScenarios = useUi((s) => s.showScenarios)
  const toggleScenarios = useUi((s) => s.toggleScenarios)
  const showPositions = useUi((s) => s.showPositions)
  const togglePositions = useUi((s) => s.togglePositions)
  const showRoadMap = useUi((s) => s.showRoadMap)
  const toggleRoadMap = useUi((s) => s.toggleRoadMap)
  const showTrendFilter = useUi((s) => s.showTrendFilter)
  const toggleTrendFilter = useUi((s) => s.toggleTrendFilter)
  const showReleases = useUi((s) => s.showReleases)
  const toggleReleases = useUi((s) => s.toggleReleases)
  const showNews = useUi((s) => s.showNews)
  const toggleNews = useUi((s) => s.toggleNews)
  const logScale = useUi((s) => s.logScale)
  const toggleLogScale = useUi((s) => s.toggleLogScale)
  const connected = useAccountConnected()
  const askForList = useChartList((s) => s.ask)
  return (
    <div className="flex flex-col gap-1">
      <div role="group" aria-label="Chart overlays" className="flex flex-col gap-1">
        {(
          [
            ['Gaps', 'g', showGaps, toggleGaps],
            ['FVGs', 'f', showFvgs, toggleFvgs],
            ['Scenarios', null, showScenarios, toggleScenarios],
            ...(connected ? [['Positions', null, showPositions, togglePositions] as const] : []),
            ['Road map', null, showRoadMap, toggleRoadMap],
            ['Trend filter', null, showTrendFilter, toggleTrendFilter],
            ['Releases', null, showReleases, toggleReleases],
            ['News', null, showNews, toggleNews],
            ['Log scale', null, logScale, toggleLogScale],
          ] as const
        ).map(([label, key, pressed, toggle]) => (
          <Button
            key={label}
            size="sm"
            variant={pressed ? 'secondary' : 'ghost'}
            aria-pressed={pressed}
            aria-keyshortcuts={key?.toUpperCase()}
            className="justify-between"
            onClick={toggle}
          >
            {label}
            {key && (
              <kbd aria-hidden className="price text-xs text-muted-foreground">
                {key.toUpperCase()}
              </kbd>
            )}
          </Button>
        ))}
      </div>
      <Button size="sm" variant="ghost" className="justify-between" onClick={askForList}>
        What is on the chart now
      </Button>
    </div>
  )
}
