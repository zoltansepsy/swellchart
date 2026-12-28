import { Check, Circle, CircleDot, Loader2 } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { Hint } from '@/components/Hint'
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { useDeleteRoadMap, useSetRoadMapStage } from '@/features/roadmap/api'
import { draftOf, isChanged } from '@/features/roadmap/draft'
import { EngineView } from '@/features/roadmap/EngineView'
import { useShowRoadMapOnChart } from '@/features/roadmap/showOnChart'
import {
  activeStage,
  arrow,
  cancelText,
  distanceText,
  headingText,
  priceText,
  timing,
  windowText,
  zoneDistance,
} from '@/features/roadmap/text'
import type { TermKey } from '@/features/help/terms'
import { errorMessage } from '@/features/settings/messages'
import { useNow } from '@/hooks/useNow'
import { formatClock } from '@/lib/format'
import type { RoadMap, RoadMapStage } from '@/lib/roadMaps'
import { useRoadMapDraft } from '@/stores/roadMapDraft'
import { useUi } from '@/stores/ui'

const dayText = (iso: string) =>
  new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(iso))

/** "Price at or below 33,000", or once reached "Reached 14 Jan 2027, low 31,420". */
function confirmText(map: RoadMap, stage: RoadMapStage): string {
  const down = stage.direction === 'down'
  if (stage.entered_at !== null) {
    const extreme =
      stage.extreme === null ? '' : `, ${down ? 'low' : 'high'} ${priceText(stage.extreme)}`
    return `Reached ${dayText(stage.entered_at)}${extreme}`
  }
  return `Price at or ${down ? 'below' : 'above'} ${priceText(map.active!.entry_price)}`
}

function doneText(map: RoadMap, stage: RoadMapStage): string {
  const down = stage.direction === 'down'
  const level = map.active!.done_level
  if (level !== null) return `When price is back ${down ? 'above' : 'below'} ${priceText(level)}`
  const turn = `${Math.round(map.reversal * 1000) / 10}% back from the ${down ? 'low' : 'high'}`
  const open = stage.low === null || stage.high === null
  return open ? turn : `${turn} and out of the zone`
}

function cancelLines(map: RoadMap): string[] {
  const { cancel_below: below, cancel_above: above, number } = map.active!
  const previous = map.stages[number - 2]
  const lines = [
    above && cancelText(above, 'above', previous),
    below && cancelText(below, 'below', previous),
  ].filter((line) => line !== null)
  return lines.length > 0 ? lines : [`Nothing yet: set a level for stage ${number}`]
}

function Fact({
  label,
  term,
  children,
}: {
  label: string
  term?: TermKey
  children: React.ReactNode
}) {
  return (
    <div>
      <dt className="relative text-xs text-muted-foreground">
        {term ? (
          <Hint term={term} name={label} flow>
            {label}
          </Hint>
        ) : (
          label
        )}
      </dt>
      <dd className="price text-sm">{children}</dd>
    </div>
  )
}

function Active({ map }: { map: RoadMap }) {
  const stage = activeStage(map)!
  const today = new Date(useNow(60_000)).toISOString().slice(0, 10)
  const window = windowText(stage.window_from, stage.window_to)
  const late = timing(stage, today)
  const distance = map.price ? zoneDistance(map.price.price, stage) : null
  return (
    <section aria-label="Active stage" className="flex flex-col gap-2">
      <p className="price font-medium">
        Stage {stage.number} of {map.stages.length}: {headingText(stage)} <Hint term="stage" bare />
      </p>
      <p className="flex flex-wrap gap-x-4 text-sm text-muted-foreground">
        {window && <span>Planned: {window}</span>}
        {late && <span>Timing: {late}</span>}
        {distance !== null && (
          <span>{distance === 0 ? distanceText(0) : `Zone: ${distanceText(distance)}`}</span>
        )}
      </p>
      {stage.note && <p className="text-sm">{stage.note}</p>}
      <dl className="flex flex-col gap-2">
        <Fact label="What confirms it">{confirmText(map, stage)}</Fact>
        <Fact label="When it is done">{doneText(map, stage)}</Fact>
        <Fact label="What cancels the road map" term="road-map-cancel">
          {cancelLines(map).map((line) => (
            <span key={line} className="block">
              {line}
            </span>
          ))}
        </Fact>
      </dl>
    </section>
  )
}

function Stages({ map }: { map: RoadMap }) {
  return (
    <ol aria-label="Stages" className="flex flex-col gap-1">
      {map.stages.map((stage) => {
        const done = stage.done_at !== null
        const active = map.active?.number === stage.number
        const state = done
          ? `Done${stage.done_by === 'manual' ? ' by hand' : ''}.`
          : map.status === 'cancelled'
            ? 'Not done.'
            : active
              ? 'Running now.'
              : 'Still to come.'
        const Icon = done ? Check : active ? CircleDot : Circle
        const window = windowText(stage.window_from, stage.window_to)
        return (
          <li key={stage.number} className="flex items-start gap-2 text-sm">
            <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
            <span className="price">
              Stage {stage.number}: {arrow(stage.direction)} {headingText(stage)}
              <span className="block text-muted-foreground">
                {window && `Planned: ${window}. `}
                {state}
              </span>
            </span>
          </li>
        )
      })}
    </ol>
  )
}

function DeleteDialog({
  map,
  open,
  onOpenChange,
}: {
  map: RoadMap
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const remove = useDeleteRoadMap()
  const confirm = () =>
    remove.mutate(map.id, {
      onSuccess: () => {
        onOpenChange(false)
        const { selection, clearSelection } = useUi.getState()
        if (selection?.kind === 'roadmap' && selection.id === String(map.id)) clearSelection()
      },
    })
  return (
    <AlertDialog open={open} onOpenChange={(next) => !remove.isPending && onOpenChange(next)}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete “{map.name}”?</AlertDialogTitle>
          <AlertDialogDescription>
            The road map and what it has followed so far are removed.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {remove.isError && (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(remove.error)}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={remove.isPending}>Keep it</AlertDialogCancel>
          <Button variant="destructive" onClick={confirm} disabled={remove.isPending}>
            {remove.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Delete road map
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

/** A road map's state and what can be done with it, for its card and for the details panel. */
export function RoadMapStatus({ map }: { map: RoadMap }) {
  const setStage = useSetRoadMapStage()
  const showOnChart = useShowRoadMapOnChart()
  const navigate = useNavigate()
  const [deleting, setDeleting] = useState(false)
  const move = (stage: number) => setStage.mutate({ id: map.id, stage })
  const [discarding, setDiscarding] = useState(false)

  const openForm = () => {
    // Already being edited: keep what is typed there.
    if (useRoadMapDraft.getState().form?.id !== map.id) {
      useRoadMapDraft.getState().open({
        id: map.id,
        revision: map.revision,
        key: crypto.randomUUID(),
        draft: draftOf(map),
        problems: {},
      })
    }
    // The inspector or sheet would cover the form.
    useUi.getState().clearSelection()
    void navigate('/road-maps')
  }
  const edit = () => {
    const { form } = useRoadMapDraft.getState()
    if (form && form.id !== map.id && isChanged(form)) setDiscarding(true)
    else openForm()
  }

  // No stage left to follow: one past the last marks all done, and restarts none.
  const current = map.stages.find((s) => s.done_at === null)?.number ?? map.stages.length + 1
  const active = map.active?.number
  return (
    <div className="flex flex-col gap-3">
      {map.status === 'active' && <Active map={map} />}
      {map.status === 'done' && <p className="font-medium">All stages done</p>}
      {map.status === 'cancelled' && map.cancelled && (
        <div className="flex flex-col gap-1">
          <p className="price font-medium">
            Cancelled: price went {map.cancelled.side} {priceText(map.cancelled.price)}
          </p>
          <p className="text-sm text-muted-foreground">
            {formatClock(map.status_at)}. Following again keeps the levels: if price is still past
            one, change the level first.
          </p>
        </div>
      )}
      <Stages map={map} />
      {setStage.isError && (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(setStage.error)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {active !== undefined && (
          <Button size="sm" disabled={setStage.isPending} onClick={() => move(active + 1)}>
            Mark stage done
          </Button>
        )}
        {(map.status === 'done' || (active !== undefined && active > 1)) && (
          <Button
            variant="outline"
            size="sm"
            disabled={setStage.isPending}
            onClick={() => move(active === undefined ? map.stages.length : active - 1)}
          >
            Step back
          </Button>
        )}
        {map.status === 'cancelled' && (
          <Button size="sm" disabled={setStage.isPending} onClick={() => move(current)}>
            Follow again
          </Button>
        )}
        <Button variant="outline" size="sm" onClick={() => showOnChart(map)}>
          Show on chart
        </Button>
        <Button variant="outline" size="sm" onClick={edit}>
          Edit
        </Button>
        <Button variant="ghost" size="sm" onClick={() => setDeleting(true)}>
          Delete
        </Button>
      </div>
      {map.active && <EngineView map={map} active={map.active} />}
      <DeleteDialog map={map} open={deleting} onOpenChange={setDeleting} />
      <AlertDialog open={discarding} onOpenChange={setDiscarding}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Discard the unsaved road map?</AlertDialogTitle>
            <AlertDialogDescription>
              The open form has changes that are not saved.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <Button variant="destructive" onClick={openForm}>
              Discard and edit
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
