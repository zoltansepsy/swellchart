import { ChevronLeft, ChevronRight, Pause, Play, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { effectiveTime, snapIndex, stepTime } from '@/features/mtf/replay/domain'
import { useReplay, type ReplaySpeed } from '@/features/mtf/replay/replayStore'
import { replayAnnouncement, replayTimeText } from '@/features/mtf/replay/text'
import { usePlayback } from '@/features/mtf/replay/usePlayback'
import type { Timeframe } from '@/lib/contract'

const SPEEDS: readonly ReplaySpeed[] = [1, 2, 4, 8]

interface ReplayBarViewProps {
  domain: readonly number[]
  time: number | null
  stepTf: Timeframe
  playing: boolean
  speed: ReplaySpeed
  /** A line under the controls: why the chart looks as it does. */
  note?: string | null
  /** What a screen reader hears after a step or a pause. */
  announcement?: string
  onTime: (t: number) => void
  onPlaying: (playing: boolean) => void
  onSpeed: (speed: ReplaySpeed) => void
  onExit: () => void
}

/** The replay controls, under the chart(s), never over them. Props only. */
export function ReplayBarView({
  domain,
  time,
  stepTf,
  playing,
  speed,
  note,
  announcement = '',
  onTime,
  onPlaying,
  onSpeed,
  onExit,
}: ReplayBarViewProps) {
  const ready = time !== null && domain.length > 0
  const index = ready ? snapIndex(domain, time) : 0
  const text = ready ? replayTimeText(time, stepTf) : 'Loading…'
  const atStart = !ready || index === 0
  const atEnd = !ready || index === domain.length - 1

  return (
    <section
      aria-label="Replay"
      className="flex shrink-0 flex-col gap-1 border-t bg-background px-3 py-2"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            size="icon"
            aria-label={`Previous ${stepTf} bar`}
            className="max-md:size-11"
            disabled={atStart}
            onClick={() => ready && onTime(stepTime(domain, time, -1))}
          >
            <ChevronLeft aria-hidden />
          </Button>
          <Button
            variant="outline"
            size="icon"
            aria-label={playing ? 'Pause replay' : 'Play replay'}
            aria-pressed={playing}
            className="max-md:size-11"
            disabled={!ready || (atEnd && !playing)}
            onClick={() => onPlaying(!playing)}
          >
            {playing ? <Pause aria-hidden /> : <Play aria-hidden />}
          </Button>
          <Button
            variant="outline"
            size="icon"
            aria-label={`Next ${stepTf} bar`}
            className="max-md:size-11"
            disabled={atEnd}
            onClick={() => ready && onTime(stepTime(domain, time, 1))}
          >
            <ChevronRight aria-hidden />
          </Button>
        </div>
        <input
          type="range"
          aria-label="Replay time"
          aria-valuetext={text}
          min={0}
          max={Math.max(0, domain.length - 1)}
          step={1}
          value={index}
          disabled={!ready}
          onChange={(e) => {
            const at = domain[Number(e.target.value)]
            if (at !== undefined) onTime(at)
          }}
          className="h-6 min-w-40 flex-1 accent-primary max-md:order-last max-md:basis-full"
        />
        <span className="price min-w-44 text-xs tabular-nums" data-testid="replay-time">
          {text}
        </span>
        <span aria-hidden className="text-xs text-muted-foreground">
          Speed
        </span>
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          spacing={0}
          aria-label="Replay speed, bars per second"
          value={String(speed)}
          onValueChange={(v) => v && onSpeed(Number(v) as ReplaySpeed)}
        >
          {SPEEDS.map((s) => (
            <ToggleGroupItem key={s} value={String(s)} aria-label={`${s} bars per second`}>
              {s}×
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <Button variant="outline" size="sm" className="max-md:h-11" onClick={onExit}>
          <X aria-hidden data-icon="inline-start" />
          Exit replay
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        Steps: {stepTf} bars. {note ? `${note} ` : ''}Panels and lists stay live; only the chart
        replays.
      </p>
      <div aria-live="polite" className="sr-only">
        {announcement}
      </div>
    </section>
  )
}

interface ReplayBarProps {
  domain: readonly number[]
  stepTf: Timeframe
  note?: string | null
  /** Fetch the summary for the next step before it is needed (playing). */
  prefetch: (t: number) => void
}

/** The replay controls on the replay store; the live region speaks after a step or a pause. */
export function ReplayBar({ domain, stepTf, note, prefetch }: ReplayBarProps) {
  const stored = useReplay((s) => s.time)
  const time = stored === null ? null : effectiveTime(domain, stored)
  const playing = useReplay((s) => s.playing)
  const speed = useReplay((s) => s.speed)
  usePlayback(domain, prefetch)

  // Spoken after a step and when paused, not on every tick while playing.
  const at = domain.length > 0 ? time : null
  const announcement =
    playing || at === null
      ? ''
      : `${replayAnnouncement(at, stepTf)}${at >= domain[domain.length - 1]! ? ' End of replay.' : ''}`

  return (
    <ReplayBarView
      domain={domain}
      time={time}
      stepTf={stepTf}
      playing={playing}
      speed={speed}
      note={note}
      announcement={announcement}
      onTime={(t) => useReplay.getState().setTime(t)}
      onPlaying={(p) => useReplay.getState().setPlaying(p)}
      onSpeed={(s) => useReplay.getState().setSpeed(s)}
      onExit={() => useReplay.getState().exit()}
    />
  )
}
