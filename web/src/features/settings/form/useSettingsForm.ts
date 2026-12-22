import { useCallback, useMemo, useState } from 'react'

import { describeError } from '@/lib/errors'
import { validationIssues, type SettingsChange } from '@/lib/settings'
import {
  boundMessage,
  getPath,
  parse,
  sameValue,
  toRaw,
  type Bound,
  type FieldSpec,
  type Parsed,
  type ParseContext,
} from './fields'

export interface FormContext {
  /** Known instrument keys, once loaded (for the instrument fields). */
  instrumentKeys?: readonly string[]
}

interface Options {
  fields: FieldSpec[]
  /** What the server has now, and the code's defaults: objects by section, as the API returns them. */
  values: object
  defaults: object
  context?: FormContext
  /** Stories and tests: unsaved edits and server errors to start with. */
  initial?: { draft?: Record<string, unknown>; serverErrors?: Record<string, string> }
}

const BOUNDS: Record<string, Bound> = {
  greater_than: 'gt',
  greater_than_equal: 'ge',
  less_than: 'lt',
  less_than_equal: 'le',
}

export function useSettingsForm({ fields, values, defaults, context, initial }: Options) {
  const [draft, setDraft] = useState<Record<string, unknown>>(initial?.draft ?? {})
  const [serverErrors, setServerErrors] = useState<Record<string, string>>(
    initial?.serverErrors ?? {},
  )
  const [formErrors, setFormErrors] = useState<string[]>([])
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)
  // A save was refused: the form lists what to fix and moves focus to the first field.
  const [attempted, setAttempted] = useState(false)
  const [focusPath, setFocusPath] = useState<string | null>(null)

  const byPath = useMemo(() => new Map(fields.map((f) => [f.path, f])), [fields])

  /** What an input holds: the edit, or the server's value. A refetch never overwrites an edit. */
  const raw = useCallback(
    (path: string): unknown => {
      if (path in draft) return draft[path]
      const spec = byPath.get(path)
      return spec ? toRaw(spec, getPath(values, path)) : undefined
    },
    [draft, byPath, values],
  )

  // Parsed values and errors, per field. Only edited fields are parsed; the others hold the
  // server's value, which is valid.
  const analysis = useMemo(() => {
    const parsed = new Map<string, Parsed>()
    const current = (path: string): unknown => {
      const spec = byPath.get(path)
      if (!spec) return getPath(values, path)
      if (!(path in draft)) return getPath(values, path)
      const p = parsed.get(path) ?? parse(spec, draft[path], ctx)
      parsed.set(path, p)
      return p.ok ? p.value : getPath(values, path)
    }
    const ctx: ParseContext = {
      get: current,
      defaultOf: (path) => getPath(defaults, path),
      instrumentKeys: context?.instrumentKeys,
    }
    const dirty = new Set<string>()
    const errors: Record<string, string> = {}
    for (const spec of fields) {
      if (spec.kind === 'readonly') continue
      // A disabled field is not checked, and its edit is not sent.
      if (spec.enabledWhen && !spec.enabledWhen(current)) continue
      const edited = spec.path in draft
      // The risk field is also checked when only its cap changed.
      const capEdited = spec.maxFrom !== undefined && spec.maxFrom in draft
      if (!edited && !capEdited) continue
      const result = parse(
        spec,
        edited ? draft[spec.path] : toRaw(spec, getPath(values, spec.path)),
        ctx,
      )
      parsed.set(spec.path, result)
      if (!result.ok) {
        errors[spec.path] = result.error
        if (edited) dirty.add(spec.path)
      } else if (edited && !sameValue(spec, result.value, getPath(values, spec.path))) {
        dirty.add(spec.path)
      }
    }
    return { dirty, errors, parsed, get: current }
  }, [draft, fields, values, defaults, context?.instrumentKeys, byPath])

  const set = useCallback((path: string, value: unknown) => {
    setDraft((d) => ({ ...d, [path]: value }))
    setServerErrors(({ [path]: _gone, ...rest }) => rest)
    setSaved(false)
    // The summary of a refused save is not repeated while the user types.
    setAttempted(false)
  }, [])

  const reset = useCallback(
    (path: string) => {
      const spec = byPath.get(path)
      if (spec) set(path, toRaw(spec, getPath(defaults, path)))
    },
    [byPath, defaults, set],
  )

  const discard = useCallback(() => {
    setDraft({})
    setServerErrors({})
    setFormErrors([])
    setAttempted(false)
  }, [])

  const dirtyPaths = fields.filter((f) => analysis.dirty.has(f.path)).map((f) => f.path)
  const errors = { ...serverErrors, ...analysis.errors }

  const changes = useCallback((): SettingsChange => {
    const out: SettingsChange = {}
    for (const path of dirtyPaths) {
      const result = analysis.parsed.get(path)
      if (!result?.ok) continue
      const [section = '', key = ''] = path.split('.')
      out[section] = { ...out[section], [key]: result.value }
    }
    return out
  }, [dirtyPaths, analysis.parsed])

  const mapIssues = useCallback(
    (error: unknown) => {
      const issues = validationIssues(error)
      if (!issues) {
        setFormErrors([describeError(error).detail])
        return null
      }
      const fieldErrors: Record<string, string> = {}
      const unmatched: string[] = []
      let first: string | null = null
      for (const issue of issues) {
        const loc = issue.loc[0] === 'body' ? issue.loc.slice(1) : issue.loc
        const joined = loc.join('.')
        const spec = fields.find((f) => joined === f.path || joined.startsWith(`${f.path}.`))
        const bound = BOUNDS[issue.type]
        let message: string
        if (spec && bound && joined === spec.path) message = boundMessage(spec, bound)
        else if (issue.type === 'int_from_float' || issue.type === 'int_parsing')
          message = 'Enter a whole number'
        else if (issue.type === 'extra_forbidden')
          message = 'The API does not know this setting: reload the page'
        else message = issue.msg.replace(/^Value error, /, '')
        if (spec) {
          const index = loc.slice(spec.path.split('.').length).find((p) => typeof p === 'number')
          if (typeof index === 'number') message += ` (item ${index + 1})`
          fieldErrors[spec.path] = message
          first ??= spec.path
        } else unmatched.push(message)
      }
      setServerErrors((e) => ({ ...e, ...fieldErrors }))
      setFormErrors(unmatched)
      return first
    },
    [fields],
  )

  /** Sends the changed fields. Returns whether the server accepted them. */
  const submit = useCallback(
    async (save: (change: SettingsChange) => Promise<unknown>): Promise<boolean> => {
      setFormErrors([])
      const firstInvalid = fields.find((f) => analysis.errors[f.path] !== undefined)
      if (firstInvalid) {
        setAttempted(true)
        setFocusPath(firstInvalid.path)
        return false
      }
      const sent = dirtyPaths
      setSaving(true)
      try {
        await save(changes())
      } catch (error) {
        const first = mapIssues(error)
        setAttempted(true)
        if (first) setFocusPath(first)
        return false
      } finally {
        setSaving(false)
      }
      // Drop what was sent, and the edits of fields that are disabled now: they were not sent, and
      // would come back as stale unsaved changes.
      const disabled = (path: string) => {
        const spec = byPath.get(path)
        return spec?.enabledWhen !== undefined && !spec.enabledWhen(analysis.get)
      }
      setDraft((d) =>
        Object.fromEntries(
          Object.entries(d).filter(([path]) => !sent.includes(path) && !disabled(path)),
        ),
      )
      setServerErrors({})
      setAttempted(false)
      setSaved(true)
      return true
    },
    [fields, analysis.errors, analysis.get, byPath, dirtyPaths, changes, mapIssues],
  )

  return {
    raw,
    /** The field's value as the form has it (API units), for `enabledWhen`. */
    get: analysis.get,
    set,
    reset,
    discard,
    submit,
    errors,
    formErrors,
    saved,
    saving,
    attempted,
    /** The field a refused save wants focused; SettingsForm shows its tab first. */
    focusPath,
    clearFocus: () => setFocusPath(null),
    dirtyPaths,
    isDirty: dirtyPaths.length > 0,
    count: dirtyPaths.length,
    /** The server's value and the default, for "Default: 10×". */
    serverValue: (path: string) => getPath(values, path),
    defaultValue: (path: string) => getPath(defaults, path),
  }
}

export type SettingsFormState = ReturnType<typeof useSettingsForm>
