import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { useAccountConnected } from '@/features/account/queries'
import { isBitcoin } from '@/features/instruments/instruments'
import { useChartList } from '@/stores/chartList'
import { useUi } from '@/stores/ui'

/**
 * Show or hide the gaps, the FVGs (shortcuts G and F), the wave counts, with a connected Bybit
 * account the positions, the road map, the trend filter's strip, the release, the news and the sudden move
 * marks; and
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
  const showMoves = useUi((s) => s.showMoves)
  const toggleMoves = useUi((s) => s.toggleMoves)
  const logScale = useUi((s) => s.logScale)
  const toggleLogScale = useUi((s) => s.toggleLogScale)
  const connected = useAccountConnected()
  const askForList = useChartList((s) => s.ask)
  const instrument = useUi((s) => s.instrument)
  // What another coin's market does not have is not offered for it.
  const bitcoin = instrument === null || isBitcoin(instrument)
  const bitcoinOnly = ['FVGs', 'Wave counts', 'Trend filter', 'Sudden moves']
  return (
    <div className="flex flex-col gap-1">
      <div role="group" aria-label="Chart overlays" className="flex flex-col gap-1">
        {(
          [
            ['Gaps', 'g', showGaps, toggleGaps],
            ['FVGs', 'f', showFvgs, toggleFvgs],
            ['Wave counts', null, showScenarios, toggleScenarios],
            ...(connected ? [['Positions', null, showPositions, togglePositions] as const] : []),
            ['Road map', null, showRoadMap, toggleRoadMap],
            ['Trend filter', null, showTrendFilter, toggleTrendFilter],
            ['Releases', null, showReleases, toggleReleases],
            ['News', null, showNews, toggleNews],
            ['Sudden moves', null, showMoves, toggleMoves],
            ['Log scale', null, logScale, toggleLogScale],
          ] as const
        )
          .filter(([label]) => bitcoin || !bitcoinOnly.includes(label))
          .map(([label, key, pressed, toggle]) => {
            // The one layer whose name alone does not say what it marks.
            const hinted = label === 'Sudden moves'
            const button = (
              <Button
                key={label}
                size="sm"
                variant={pressed ? 'secondary' : 'ghost'}
                aria-pressed={pressed}
                aria-keyshortcuts={key?.toUpperCase()}
                className={hinted ? 'flex-1 justify-between' : 'justify-between'}
                onClick={toggle}
              >
                {label}
                {key && (
                  <kbd aria-hidden className="price text-xs text-muted-foreground">
                    {key.toUpperCase()}
                  </kbd>
                )}
              </Button>
            )
            return hinted ? (
              <div key={label} className="relative flex items-center gap-1">
                {button}
                <Hint term="sudden-move" bare />
              </div>
            ) : (
              button
            )
          })}
      </div>
      {!bitcoin && (
        <p className="px-2 text-xs text-muted-foreground">
          Wave counts, FVGs and the trend filter are for Bitcoin only.
        </p>
      )}
      <Button size="sm" variant="ghost" className="justify-between" onClick={askForList}>
        What is on the chart now
      </Button>
    </div>
  )
}
