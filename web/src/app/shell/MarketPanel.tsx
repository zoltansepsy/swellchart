import { ContextSection } from '@/app/shell/lazyViews'
import { TimeframePicker } from '@/app/shell/TimeframePicker'
import { OverlayToggles } from '@/app/shell/OverlayToggles'
import { PivotPicker } from '@/app/shell/PivotPicker'
import { WatchList } from '@/features/instruments/WatchList'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-1 border-b p-2 last:border-b-0">
      <h2 className="px-1 text-xs text-muted-foreground">{title}</h2>
      {children}
    </section>
  )
}

/** Instrument, timeframe and overlays: the market controls shared by the rail, side panel and sheet. */
export function MarketPanel({
  onSelectInstrument,
  showTimeframes = true,
}: {
  onSelectInstrument?: (key: string) => void
  showTimeframes?: boolean
}) {
  return (
    <div className="flex flex-col">
      {/* First, so that it is in view: it says when the calendar may be out of date. */}
      <ContextSection />
      <Section title="Watchlist">
        <WatchList onSelect={onSelectInstrument} />
      </Section>
      {showTimeframes && (
        <Section title="Timeframe">
          <TimeframePicker orientation="vertical" />
        </Section>
      )}
      <Section title="Overlays">
        <OverlayToggles />
        <PivotPicker />
      </Section>
    </div>
  )
}
