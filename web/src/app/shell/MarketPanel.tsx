import { ContextSection, LayerSection } from '@/app/shell/lazyViews'
import { TimeframePicker } from '@/app/shell/TimeframePicker'
import { label } from '@/features/help/terms'
import { WatchList } from '@/features/instruments/WatchList'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-1 border-b p-2 last:border-b-0">
      <h2 className="px-1 text-xs text-muted-foreground">{title}</h2>
      {children}
    </section>
  )
}

/**
 * The market controls shared by the rail, side panel and sheet: the markets, the Market mood and,
 * where the screen has no Layers button (a phone), the layers.
 */
export function MarketPanel({
  onSelectInstrument,
  showTimeframes = true,
  showLayers = false,
}: {
  onSelectInstrument?: (key: string) => void
  showTimeframes?: boolean
  showLayers?: boolean
}) {
  return (
    <div className="flex flex-col">
      <Section title="Watchlist">
        <WatchList onSelect={onSelectInstrument} />
      </Section>
      {/* Market mood and the next release: below a long list, reached by scrolling the panel. */}
      <ContextSection />
      {showTimeframes && (
        <Section title="Timeframe">
          <TimeframePicker orientation="vertical" />
        </Section>
      )}
      {showLayers && (
        <Section title={label('layers')}>
          <LayerSection />
        </Section>
      )}
    </div>
  )
}
