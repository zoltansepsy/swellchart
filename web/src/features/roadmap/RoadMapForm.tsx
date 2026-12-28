import { Loader2, Plus, Trash2 } from 'lucide-react'
import { useEffect, useId, useRef, type FormEvent, type ReactNode } from 'react'

import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import type { TermKey } from '@/features/help/terms'
import { instrumentName, useInstruments, withData } from '@/features/instruments/instruments'
import { useSaveRoadMap } from '@/features/roadmap/api'
import {
  defaultCancel,
  directionOf,
  draftOf,
  draftProblems,
  emptyStage,
  NAME_MAX,
  NOTE_MAX,
  reversalOf,
  stagesOf,
  typedZone,
  type FormDraft,
  type StageDraft,
} from '@/features/roadmap/draft'
import { ZoneMeasure } from '@/features/roadmap/ZoneMeasure'
import { errorMessage } from '@/features/settings/messages'
import { ApiError } from '@/lib/api'
import type { RoadMap } from '@/lib/roadMaps'
import { useRoadMapDraft, type OpenForm } from '@/stores/roadMapDraft'
import type { Direction } from '@/lib/contract'

const isConflict = (error: unknown, code: 'revision' | 'key') =>
  error instanceof ApiError &&
  error.status === 409 &&
  typeof error.detail === 'object' &&
  error.detail !== null &&
  'code' in error.detail &&
  error.detail.code === code

function Field({
  label,
  problem,
  term,
  help,
  children,
}: {
  label: string
  problem: string | undefined
  term?: TermKey
  /** Under the field: what to type. */
  help?: string
  children: (props: {
    id: string
    'aria-invalid': boolean
    'aria-describedby': string | undefined
  }) => ReactNode
}) {
  const id = useId()
  const error = `${id}-problem`
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="flex items-center gap-2">
        <Label htmlFor={id}>{label}</Label>
        {term && <Hint term={term} name={label} bare />}
      </div>
      {children({
        id,
        'aria-invalid': problem !== undefined,
        'aria-describedby':
          problem !== undefined ? error : help === undefined ? undefined : `${id}-help`,
      })}
      {help !== undefined && problem === undefined && (
        <p id={`${id}-help`} className="text-xs text-muted-foreground">
          {help}
        </p>
      )}
      {problem !== undefined && (
        <p id={error} className="text-sm text-destructive">
          {problem}
        </p>
      )}
    </div>
  )
}

export function RoadMapForm({
  form,
  maps,
  maxStages,
  reload,
}: {
  form: OpenForm
  maps: readonly RoadMap[]
  maxStages: number
  /** Reads the road maps again: after a 409. */
  reload: () => Promise<readonly RoadMap[] | undefined>
}) {
  const { draft, problems } = form
  const instruments = useInstruments().data ?? []
  const save = useSaveRoadMap()
  const change = useRoadMapDraft((s) => s.change)
  const close = useRoadMapDraft((s) => s.close)
  const element = useRef<HTMLFormElement>(null)
  // Set by a refused save: the first field with a problem takes the focus, once it is marked.
  const focusProblem = useRef(false)
  useEffect(() => {
    if (!focusProblem.current) return
    focusProblem.current = false
    element.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [problems])

  const set = (changed: Partial<FormDraft>) => change({ draft: { ...draft, ...changed } })
  const setStage = (key: string, changed: Partial<StageDraft>) =>
    set({ stages: draft.stages.map((s) => (s.key === key ? { ...s, ...changed } : s)) })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (save.isPending) return
    const found = draftProblems(draft)
    focusProblem.current = Object.keys(found).length > 0
    change({ problems: found, ...(form.notice === 'unread' && { notice: undefined }) })
    if (Object.keys(found).length > 0) return
    const body = { name: draft.name.trim(), reversal: reversalOf(draft), stages: stagesOf(draft) }
    const sent = { key: form.key, draft }
    save.mutate(
      form.id === null
        ? { id: null, sent, body: { ...body, instrument: draft.instrument } }
        : { id: form.id, sent, body: { ...body, revision: form.revision } },
    )
  }

  const startAgain = async () => {
    const found = (await reload())?.find((m) => m.id === form.id)
    // Another form can have been opened meanwhile: it is not this answer's to fill or close.
    if (useRoadMapDraft.getState().form?.key !== form.key) return
    save.reset()
    const stored = found && draftOf(found)
    if (stored) change({ draft: stored, base: stored, revision: found.revision, problems: {} })
    else if (form.id !== null) close()
  }

  const current = maps.find((m) => m.id === form.id)
  const nameOf = (key: string) => {
    const found = instruments.find((i) => i.key === key)
    return found ? instrumentName(found) : key
  }
  return (
    <form
      ref={element}
      noValidate
      onSubmit={submit}
      aria-label={form.id === null ? 'New road map' : `Edit ${current?.name ?? 'road map'}`}
      className="flex flex-col gap-4 rounded-lg border bg-card p-4"
    >
      <div className="flex items-center gap-2">
        <h2 className="font-semibold">{form.id === null ? 'New road map' : 'Edit road map'}</h2>
        <Hint term="road-map" bare />
      </div>
      <Field label="Name" problem={problems.name}>
        {(props) => (
          <Input
            {...props}
            autoFocus
            autoComplete="off"
            maxLength={NAME_MAX}
            value={draft.name}
            onChange={(e) => set({ name: e.target.value })}
          />
        )}
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        {form.id === null ? (
          <Field label="Market" problem={undefined}>
            {(props) => (
              <Select value={draft.instrument} onValueChange={(v) => set({ instrument: v })}>
                <SelectTrigger {...props} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {withData(instruments).map((i) => (
                    <SelectItem key={i.key} value={i.key}>
                      {instrumentName(i)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </Field>
        ) : (
          <div className="flex flex-col gap-1 text-sm">
            <span className="font-medium">Market</span>
            <span>{nameOf(draft.instrument)}</span>
          </div>
        )}
        <Field
          label="Stage is done after price turns back (%)"
          problem={problems.reversal}
          help="With 20, a stage is done once price has reached its zone, turned back 20% from the low or high, and left the zone."
        >
          {(props) => (
            <Input
              {...props}
              inputMode="decimal"
              autoComplete="off"
              value={draft.reversal}
              onChange={(e) => set({ reversal: e.target.value })}
            />
          )}
        </Field>
      </div>

      {draft.stages.map((stage, i) => {
        const direction = directionOf(draft, i)
        const number = i + 1
        const text = (
          field: 'low' | 'high' | 'cancelBelow' | 'cancelAbove',
          label: string,
          placeholder?: string,
          term?: TermKey,
        ) => (
          <Field label={label} term={term} problem={problems[`${stage.key}.${field}`]}>
            {(props) => (
              <Input
                {...props}
                inputMode="decimal"
                autoComplete="off"
                placeholder={placeholder}
                value={stage[field]}
                onChange={(e) => setStage(stage.key, { [field]: e.target.value })}
              />
            )}
          </Field>
        )
        const day = (field: 'from' | 'to', label: string) => (
          <Field label={label} problem={problems[`${stage.key}.${field}`]}>
            {(props) => (
              <Input
                {...props}
                type="date"
                value={stage[field]}
                onChange={(e) => setStage(stage.key, { [field]: e.target.value })}
              />
            )}
          </Field>
        )
        const fallback = defaultCancel(draft, i) ?? undefined
        const zone = typedZone(stage)
        return (
          <fieldset key={stage.key} className="flex min-w-0 flex-col gap-3 rounded-md border p-3">
            <legend className="px-1 text-sm font-medium">
              Stage {number}: {direction} <Hint term="stage" bare />
            </legend>
            {i === 0 && (
              <ToggleGroup
                type="single"
                variant="outline"
                size="sm"
                aria-label="Direction of stage 1"
                value={draft.first}
                onValueChange={(v) => v && set({ first: v as Direction })}
              >
                <ToggleGroupItem value="down">Down</ToggleGroupItem>
                <ToggleGroupItem value="up">Up</ToggleGroupItem>
              </ToggleGroup>
            )}
            <div className="grid grid-cols-2 gap-3">
              {text('low', 'From price', direction === 'down' ? 'Open end' : undefined)}
              {text('high', 'To price', direction === 'up' ? 'Open end' : undefined)}
              {day('from', 'Earliest')}
              {day('to', 'Latest')}
              {text(
                'cancelBelow',
                'Cancel below',
                direction === 'up' ? fallback : undefined,
                'road-map-cancel',
              )}
              {text(
                'cancelAbove',
                'Cancel above',
                direction === 'down' ? fallback : undefined,
                'road-map-cancel',
              )}
            </div>
            <ZoneMeasure zone={zone && { instrument: draft.instrument, ...zone }} />
            {i === 0 && !stage.cancelBelow && !stage.cancelAbove && (
              <p className="text-sm text-muted-foreground">
                Without a level here, no price cancels the road map during stage 1.
              </p>
            )}
            <Field label="Note" problem={problems[`${stage.key}.note`]}>
              {(props) => (
                <Textarea
                  {...props}
                  maxLength={NOTE_MAX}
                  value={stage.note}
                  onChange={(e) => setStage(stage.key, { note: e.target.value })}
                />
              )}
            </Field>
            {draft.stages.length > 1 && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="self-start"
                onClick={() => {
                  const stages = draft.stages.filter((s) => s.key !== stage.key)
                  // Removing the first stage makes the second one first, with its direction.
                  set(i === 0 ? { stages, first: directionOf(draft, 1) } : { stages })
                }}
              >
                <Trash2 aria-hidden />
                Remove stage {number}
              </Button>
            )}
          </fieldset>
        )
      })}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="self-start"
        disabled={draft.stages.length >= maxStages}
        onClick={() => set({ stages: [...draft.stages, emptyStage()] })}
      >
        <Plus aria-hidden />
        Add stage
      </Button>

      {form.notice && (
        <p role="alert" className="text-sm text-destructive">
          {form.notice === 'unread'
            ? 'This road map was already saved, but it could not be loaded. Check the connection and save again.'
            : `Already saved for ${nameOf(form.notice.instrument)}. The instrument cannot be changed: delete this road map and write a new one.`}
        </p>
      )}
      {/* The notice says more than the server's "already saved". */}
      {save.isError && !(form.notice && isConflict(save.error, 'key')) && (
        <div role="alert" className="flex flex-col items-start gap-2 text-sm text-destructive">
          <p>{errorMessage(save.error)}</p>
          {isConflict(save.error, 'revision') && (
            <Button type="button" variant="outline" size="sm" onClick={() => void startAgain()}>
              Reload it
            </Button>
          )}
        </div>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Loader2 className="animate-spin" aria-hidden />}
          Save road map
        </Button>
        <Button type="button" variant="ghost" onClick={close}>
          Cancel
        </Button>
      </div>
    </form>
  )
}
