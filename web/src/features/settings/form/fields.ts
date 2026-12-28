/**
 * The settings forms are driven by tables of fields (personalFields.ts, analysisFields.ts). A field
 * says how its value is shown (`kind`), its unit and its bounds in the API's units, which mirror
 * backend/src/swellchart/settings.py. The functions below turn an API value into what an input
 * holds (`toRaw`), and what an input holds into an API value or a message (`parse`).
 */
import {
  clean,
  formatInput,
  fractionToPercent,
  parseList,
  parseNumber,
  percentToFraction,
} from './units'

export type FieldKind =
  | 'number'
  | 'integer'
  | 'percent'
  | 'toggle'
  | 'select'
  | 'instrument'
  | 'text'
  | 'date'
  | 'time'
  | 'timeRange'
  | 'timezone'
  | 'numberList'
  | 'percentList'
  | 'textList'
  | 'timeframeSet'
  | 'record'
  | 'readonly'

export const CANDLE_TIMEFRAMES = ['15m', '1h', '4h', '1d', '1w'] as const
export const DEGREES = ['Cycle', 'Primary', 'Intermediate', 'Minor', 'Minute', 'Minuette'] as const

export interface Option {
  value: string
  label: string
}

export interface RecordSpec {
  /** Whose values are edited: the timeframes or degrees present in the value, or its own keys. */
  keys: 'timeframes' | 'degrees' | 'own'
  item: 'integer' | 'select' | 'triple' | 'textList'
  options?: Option[]
  ge?: number
  pattern?: RegExp
  patternHint?: string
  /** textList items must be known instrument keys. */
  instrumentKeys?: boolean
}

export interface FieldSpec {
  /** 'risk.max_leverage': section, then key. */
  path: string
  label: string
  help?: string
  kind: FieldKind
  /** An addon after the input: 'USD', '×', '× ATR(14)', 'days'. Percent kinds show '%'. */
  unit?: string
  // Bounds in API units (fractions for percent kinds).
  gt?: number
  ge?: number
  lt?: number
  le?: number
  /** Commas may group thousands (Account equity only); elsewhere a comma is a decimal point. */
  grouping?: boolean
  /** instrument kind: only watched instruments are offered. */
  watchedOnly?: boolean
  /** Empty input means null. */
  nullable?: boolean
  /** The path whose current value is an inclusive maximum (the risk cap). */
  maxFrom?: string
  options?: Option[]
  pattern?: RegExp
  patternHint?: string
  /** textList items are upper-cased (gap markets). */
  upper?: boolean
  /** textList items must be known instrument keys. */
  instrumentKeys?: boolean
  minItems?: number
  record?: RecordSpec
  /**
   * The spec marks the default *calibrate*: it is tuned after the first backtest. A string says
   * when instead.
   */
  calibrate?: boolean | string
  enabledWhen?: (get: (path: string) => unknown) => boolean
  /** A line under the control computed from the form's values, e.g. what 1% of equity is. */
  hint?: (get: (path: string) => unknown) => string | null
  /** Readonly kinds: how to show the value. */
  format?: (value: unknown) => string
}

export interface FieldGroup {
  title?: string
  description?: string
  fields: FieldSpec[]
}

export interface FormPage {
  id: string
  label: string
  groups: FieldGroup[]
}

export const pageFields = (pages: readonly FormPage[]): FieldSpec[] =>
  pages.flatMap((page) => page.groups.flatMap((group) => group.fields))

export const fieldId = (path: string) => `setting-${path.replace('.', '-')}`

/** A section's value by `section.key`. */
export function getPath(values: object, path: string): unknown {
  const [section = '', key = ''] = path.split('.')
  const part = (values as Record<string, unknown>)[section]
  return typeof part === 'object' && part !== null
    ? (part as Record<string, unknown>)[key]
    : undefined
}

export interface TimeRangeRaw {
  on: boolean
  from: string
  to: string
}

export const DEFAULT_QUIET_HOURS = { from: '23:00', to: '07:00' }

export interface ParseContext {
  /** The value of another field as the form has it now (API units). */
  get: (path: string) => unknown
  /** The code's default for a field (API units). */
  defaultOf: (path: string) => unknown
  /** Known instrument keys, once loaded. */
  instrumentKeys?: readonly string[]
}

export type Parsed = { ok: true; value: unknown } | { ok: false; error: string }

const fail = (error: string): Parsed => ({ ok: false, error })
const ok = (value: unknown): Parsed => ({ ok: true, value })

const isPercent = (kind: FieldKind) => kind === 'percent' || kind === 'percentList'

/** Display unit of a bound or an input. */
function unitOf(spec: Pick<FieldSpec, 'kind' | 'unit'>): string {
  return isPercent(spec.kind) ? '%' : (spec.unit ?? '')
}

/** Units that are words, in the singular for one: "At least 1 count". */
const ONE: Record<string, string> = {
  counts: 'count',
  points: 'point',
  candles: 'candle',
  messages: 'message',
  deviations: 'deviation',
}

const withUnit = (n: number, unit: string) =>
  unit === ''
    ? String(n)
    : unit === '%' || unit === '×'
      ? `${n}${unit}`
      : `${n} ${(n === 1 && ONE[unit]) || unit}`

export type Bound = 'gt' | 'ge' | 'lt' | 'le'

/** The message for one violated bound, in display units: "At most 2%", "At least 1×". */
export function boundMessage(
  spec: Pick<FieldSpec, 'kind' | 'unit' | 'gt' | 'ge' | 'lt' | 'le'>,
  bound: Bound,
): string {
  const limit = spec[bound] ?? 0
  const shown = clean(isPercent(spec.kind) ? fractionToPercent(limit) : limit)
  const text = withUnit(shown, unitOf(spec))
  switch (bound) {
    case 'gt':
      return `More than ${text}`
    case 'ge':
      return `At least ${text}`
    case 'lt':
      return `Less than ${text}`
    case 'le':
      return `At most ${text}`
  }
}

function violated(spec: FieldSpec, value: number): Bound | null {
  if (spec.gt !== undefined && !(value > spec.gt)) return 'gt'
  if (spec.ge !== undefined && !(value >= spec.ge)) return 'ge'
  if (spec.lt !== undefined && !(value < spec.lt)) return 'lt'
  if (spec.le !== undefined && !(value <= spec.le)) return 'le'
  return null
}

const TIME = /^([01][0-9]|2[0-3]):[0-5][0-9]$/

function validDate(text: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false
  const date = new Date(`${text}T00:00:00Z`)
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(text)
}

// Raw values -----------------------------------------------------------------------------------

const asList = (value: unknown): unknown[] => (Array.isArray(value) ? (value as unknown[]) : [])

function recordKeys(spec: RecordSpec, value: Record<string, unknown>): string[] {
  const present = Object.keys(value)
  if (spec.keys === 'own') return present
  const order: readonly string[] = spec.keys === 'degrees' ? DEGREES : CANDLE_TIMEFRAMES
  return order.filter((key) => present.includes(key))
}

function itemToRaw(item: RecordSpec['item'], value: unknown): unknown {
  switch (item) {
    case 'integer':
      return String(value)
    case 'select':
      return String(value)
    case 'triple':
      return asList(value).map(String)
    case 'textList':
      return asList(value).join(', ')
  }
}

/** What an input holds for an API value. Numbers are strings, so a half-typed "1." survives. */
export function toRaw(spec: FieldSpec, value: unknown): unknown {
  switch (spec.kind) {
    case 'number':
    case 'integer':
      return value === null || value === undefined ? '' : formatInput(Number(value))
    case 'percent':
      return value === null || value === undefined
        ? ''
        : formatInput(fractionToPercent(Number(value)))
    case 'toggle':
      return value === true
    case 'timeRange': {
      const saved = Array.isArray(value) ? (value as string[]) : []
      return {
        on: saved.length === 2,
        from: saved[0] ?? DEFAULT_QUIET_HOURS.from,
        to: saved[1] ?? DEFAULT_QUIET_HOURS.to,
      } satisfies TimeRangeRaw
    }
    case 'numberList':
      return asList(value)
        .map((n) => formatInput(Number(n)))
        .join(', ')
    case 'percentList':
      return asList(value)
        .map((n) => formatInput(fractionToPercent(Number(n))))
        .join(', ')
    case 'textList':
      return asList(value).join(', ')
    case 'timeframeSet':
      return asList(value).map(String)
    case 'record': {
      const record = (value ?? {}) as Record<string, unknown>
      const item = spec.record?.item ?? 'text'
      return Object.fromEntries(
        recordKeys(spec.record!, record).map((key) => [
          key,
          itemToRaw(item as RecordSpec['item'], record[key]),
        ]),
      )
    }
    case 'readonly':
      return undefined
    default:
      return value === null || value === undefined ? '' : String(value)
  }
}

function parseNumberText(spec: FieldSpec, text: string, integer: boolean): Parsed {
  // A whole number has no decimal part, so a comma in it can only group: 1,000 is 1000.
  const n = parseNumber(text, { grouping: spec.grouping || integer })
  if (n === null) return spec.nullable ? ok(null) : fail('Enter a number')
  if (Number.isNaN(n) || !Number.isFinite(n))
    return fail(integer ? 'Enter a whole number' : 'Enter a number')
  if (integer && !Number.isInteger(n)) return fail('Enter a whole number')
  const value = isPercent(spec.kind) ? percentToFraction(n) : n
  const bound = violated(spec, value)
  return bound ? fail(boundMessage(spec, bound)) : ok(value)
}

function parseNumberList(spec: FieldSpec, text: string): Parsed {
  const items = parseList(text)
  if (items.length < (spec.minItems ?? 1)) return fail('Enter at least one value')
  const values: number[] = []
  for (const item of items) {
    const n = parseNumber(item)
    if (n === null || Number.isNaN(n)) return fail(`"${item}" is not a number`)
    const value = isPercent(spec.kind) ? percentToFraction(n) : n
    const bound = violated(spec, value)
    if (bound) return fail(`${item}: ${boundMessage(spec, bound).toLowerCase()}`)
    values.push(value)
  }
  return ok(values)
}

function parseTextList(
  items: string[],
  spec: { upper?: boolean; instrumentKeys?: boolean; minItems?: number },
  ctx: ParseContext,
): Parsed {
  const list = (spec.upper ? items.map((i) => i.toUpperCase()) : items).filter(
    (item, index, all) => all.indexOf(item) === index,
  )
  if (list.length < (spec.minItems ?? 0)) return fail('Enter at least one value')
  if (spec.instrumentKeys && ctx.instrumentKeys) {
    const unknown = list.filter((key) => !ctx.instrumentKeys!.includes(key))
    if (unknown.length > 0) return fail(`Unknown market: ${unknown.join(', ')}`)
  }
  return ok(list)
}

function parseRecord(spec: FieldSpec, raw: Record<string, unknown>, ctx: ParseContext): Parsed {
  const rs = spec.record!
  const out: Record<string, unknown> = {}
  for (const [key, item] of Object.entries(raw)) {
    let parsed: Parsed
    switch (rs.item) {
      case 'integer': {
        const n = parseNumber(String(item), { grouping: true })
        if (n === null || Number.isNaN(n) || !Number.isInteger(n)) {
          parsed = fail('Enter a whole number')
        } else if (rs.ge !== undefined && n < rs.ge) {
          parsed = fail(`At least ${rs.ge}`)
        } else parsed = ok(n)
        break
      }
      case 'select':
        parsed = (rs.options ?? []).some((o) => o.value === item) ? ok(item) : fail('Choose one')
        break
      case 'triple': {
        const parts = asList(item).map((p) => String(p).trim())
        const bad = parts.find((p) => !(rs.pattern ?? /./).test(p))
        parsed =
          parts.length !== 3 || bad !== undefined
            ? fail(rs.patternHint ?? 'Enter a value')
            : ok(parts)
        break
      }
      case 'textList':
        parsed = parseTextList(parseList(String(item)), { instrumentKeys: rs.instrumentKeys }, ctx)
        break
    }
    if (!parsed.ok) return fail(`${key}: ${parsed.error}`)
    out[key] = parsed.value
  }
  return ok(out)
}

/** The API value for what an input holds, or a message in display units. */
export function parse(spec: FieldSpec, raw: unknown, ctx: ParseContext): Parsed {
  switch (spec.kind) {
    case 'number':
    case 'percent':
    case 'integer': {
      const parsed = parseNumberText(spec, String(raw ?? ''), spec.kind === 'integer')
      if (parsed.ok && spec.maxFrom && typeof parsed.value === 'number') {
        const max = ctx.get(spec.maxFrom)
        if (typeof max === 'number' && parsed.value > max)
          return fail(`At most your risk cap, ${withUnit(fractionToPercent(max), '%')}`)
      }
      return parsed
    }
    case 'toggle':
      return ok(raw === true)
    case 'select': {
      const value = String(raw ?? '')
      if (value === '' && spec.nullable) return ok(null)
      return (spec.options ?? []).some((o) => o.value === value) ? ok(value) : fail('Choose one')
    }
    case 'instrument': {
      const value = String(raw ?? '')
      if (value === '') return fail('Choose a market')
      if (ctx.instrumentKeys && !ctx.instrumentKeys.includes(value))
        return fail(`Unknown market: ${value}`)
      return ok(value)
    }
    case 'text': {
      const value = String(raw ?? '').trim()
      return value === '' ? fail('Enter a value') : ok(value)
    }
    case 'timezone': {
      const value = String(raw ?? '').trim()
      return value === '' ? fail('Choose a time zone') : ok(value)
    }
    case 'date': {
      const value = String(raw ?? '')
      return validDate(value) ? ok(value) : fail('Enter a date as YYYY-MM-DD')
    }
    case 'time': {
      const value = String(raw ?? '')
      return TIME.test(value) ? ok(value) : fail('Enter a time as HH:MM')
    }
    case 'timeRange': {
      const range = raw as TimeRangeRaw
      if (!range.on) return ok(null)
      if (!TIME.test(range.from) || !TIME.test(range.to)) return fail('Enter both times as HH:MM')
      if (range.from === range.to) return fail('Start and end must differ')
      return ok([range.from, range.to])
    }
    case 'numberList':
    case 'percentList':
      return parseNumberList(spec, String(raw ?? ''))
    case 'textList': {
      const parsed = parseTextList(parseList(String(raw ?? '')), spec, ctx)
      if (parsed.ok && spec.pattern) {
        const bad = (parsed.value as string[]).find((i) => !spec.pattern!.test(i))
        if (bad !== undefined) return fail(spec.patternHint ?? `"${bad}" is not valid`)
      }
      return parsed
    }
    case 'timeframeSet': {
      const chosen = asList(raw).map(String)
      if (chosen.length < (spec.minItems ?? 0)) return fail('Choose at least one')
      // The default's order first, then the rest in timeframe order, so a set equal to the
      // default is emitted as the default and is not stored as an override.
      const first = asList(ctx.defaultOf(spec.path)).map(String)
      const ordered = [
        ...first.filter((t) => chosen.includes(t)),
        ...CANDLE_TIMEFRAMES.filter((t) => chosen.includes(t) && !first.includes(t)),
      ]
      return ok(ordered)
    }
    case 'record':
      return parseRecord(spec, raw as Record<string, unknown>, ctx)
    case 'readonly':
      return ok(undefined)
  }
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false
  if (Array.isArray(a) !== Array.isArray(b)) return false
  const ka = Object.keys(a)
  const kb = Object.keys(b)
  return (
    ka.length === kb.length &&
    ka.every((k) => deepEqual((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]))
  )
}

/** Two API values are the same setting. A timeframe set is compared as a set. */
export function sameValue(spec: FieldSpec, a: unknown, b: unknown): boolean {
  if (spec.kind === 'timeframeSet') {
    const sa = new Set(asList(a))
    const sb = new Set(asList(b))
    return sa.size === sb.size && [...sa].every((x) => sb.has(x))
  }
  return deepEqual(a ?? null, b ?? null)
}

/** The text of a bound in display units, for help such as "Default: 10×". */
export function displayValue(spec: FieldSpec, value: unknown): string {
  switch (spec.kind) {
    case 'percent':
      return value === null || value === undefined
        ? 'not set'
        : withUnit(fractionToPercent(Number(value)), '%')
    case 'number':
    case 'integer':
      return value === null || value === undefined
        ? 'not set'
        : withUnit(clean(Number(value)), spec.unit ?? '')
    case 'toggle':
      return value === true ? 'On' : 'Off'
    case 'timeRange':
      return Array.isArray(value) ? `${value[0]}–${value[1]}` : 'Off'
    case 'timeframeSet':
    case 'textList':
      return asList(value).join(', ') || 'none'
    case 'numberList':
      return asList(value).join(', ')
    case 'percentList':
      return asList(value)
        .map((n) => `${fractionToPercent(Number(n))}%`)
        .join(', ')
    case 'select':
      if (value === null || value === undefined) return 'not set'
      return spec.options?.find((o) => o.value === value)?.label ?? String(value)
    case 'record':
      return Object.entries((value ?? {}) as Record<string, unknown>)
        .map(([k, v]) => `${k} ${asList(v).length > 0 ? asList(v).join('/') : String(v)}`)
        .join(', ')
    default:
      return value === null || value === undefined ? '' : String(value)
  }
}
