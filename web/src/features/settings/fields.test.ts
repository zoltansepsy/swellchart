import { describe, expect, it } from 'vitest'

import defaults from '@/test/settings-defaults.json'
import { ANALYSIS_PAGES } from './analysisFields'
import {
  boundMessage,
  displayValue,
  getPath,
  pageFields,
  parse,
  sameValue,
  toRaw,
  type FieldSpec,
  type ParseContext,
} from './form/fields'
import { PERSONAL_PAGES, SHOW_VIEW_SETTING, VIEW_FIELD } from './personalFields'

const all = { user: defaults.user, analysis: defaults.analysis }
const specs = [
  ...pageFields(PERSONAL_PAGES),
  ...pageFields(ANALYSIS_PAGES),
  // Hidden for now, and checked like the others.
  ...(SHOW_VIEW_SETTING ? [] : [VIEW_FIELD]),
]
/** Settings the app writes by itself, and `news_tree`, whose switch comes when the news list
 * knows Tree News. */
const WITHOUT_FIELD = ['display.seen', 'alerts.news_tree']
/** Read by nothing, so not shown: the values stay as they are. */
const READ_BY_NOTHING = ['swings.atr_multiples', 'swings.percent_levels']
const PLAIN_NUMBERS = [
  'waves.confidence_temperature',
  'waves.confluence_weight_cme_gap',
  'waves.confluence_weight_fvg',
  'waves.confluence_weight_higher_tf',
  'waves.fib_sigma',
  'waves.move_on_retrace',
  'waves.running_flat_penalty',
  'waves.score_prior_weight',
  'waves.soft_invalidation_penalty',
  'waves.target_weight_child',
  'waves.target_weight_parent',
  'waves.unresolved_subwave_penalty',
]
const specOf = (path: string): FieldSpec => specs.find((s) => s.path === path)!

const ctx: ParseContext = {
  get: (path) =>
    getPath(
      path.startsWith('risk') || path.startsWith('alerts') ? defaults.user : defaults.analysis,
      path,
    ),
  defaultOf: (path) =>
    getPath(
      path.startsWith('risk') || path.startsWith('alerts') || path.startsWith('display')
        ? defaults.user
        : defaults.analysis,
      path,
    ),
}

function leafPaths(root: Record<string, Record<string, unknown>>): string[] {
  return Object.entries(root).flatMap(([section, part]) =>
    Object.keys(part).map((key) => `${section}.${key}`),
  )
}

describe('the field tables', () => {
  it('have exactly one field for every setting, and none for an unknown one', () => {
    const known = [...leafPaths(all.user), ...leafPaths(all.analysis)]
      .filter((path) => ![...WITHOUT_FIELD, ...READ_BY_NOTHING].includes(path))
      .sort()
    expect(specs.map((s) => s.path).sort()).toEqual(known)
  })

  it('say what each does, and its unit where it has one', () => {
    for (const spec of specs) expect(spec.help, spec.path).toBeTruthy()
    const counted = ['integer', 'number']
    const without = specs
      .filter((s) => counted.includes(s.kind) && !s.unit)
      .map((s) => s.path)
      .sort()
    // Plain numbers on a scale that the help names.
    expect(without).toEqual(PLAIN_NUMBERS)
  })

  it('round trip every default through the input text', () => {
    for (const spec of specs.filter((s) => s.kind !== 'readonly')) {
      const root = ctx.defaultOf(spec.path)
      const parsed = parse(spec, toRaw(spec, root), ctx)
      expect(parsed.ok, `${spec.path}: ${parsed.ok ? '' : parsed.error}`).toBe(true)
      if (parsed.ok) expect(sameValue(spec, parsed.value, root), spec.path).toBe(true)
    }
  })

  it('shows the minimum likelihood as a percent', () => {
    const spec = specOf('risk.min_relative_confidence')
    expect(toRaw(spec, 0.05)).toBe('5')
    expect(parse(spec, '7', ctx)).toEqual({ ok: true, value: 0.07 })
  })

  it('leaves the view unchosen, or one of the two', () => {
    expect(toRaw(VIEW_FIELD, null)).toBe('')
    expect(parse(VIEW_FIELD, '', ctx)).toEqual({ ok: true, value: null })
    expect(parse(VIEW_FIELD, 'pro', ctx)).toEqual({ ok: true, value: 'pro' })
    expect(displayValue(VIEW_FIELD, null)).toBe('not set')
    // Off for a server that does not have the setting.
    expect(VIEW_FIELD.enabledWhen!(() => undefined)).toBe(false)
    expect(VIEW_FIELD.enabledWhen!(() => null)).toBe(true)
  })

  it('emit timeframe sets in the default order', () => {
    const spec = specOf('data.timeframes')
    const parsed = parse(spec, ['15m', '1w', '1d', '4h', '1h'], ctx)
    expect(parsed).toEqual({ ok: true, value: ['1w', '1d', '4h', '1h', '15m'] })
  })
})

describe('bound messages', () => {
  const message = (path: string, text: string) => {
    const parsed = parse(specOf(path), text, ctx)
    return parsed.ok ? null : parsed.error
  }

  it('speak in display units', () => {
    expect(message('risk.risk_per_trade_cap', '3')).toBe('At most 2%')
    expect(message('risk.max_leverage', '0.5')).toBe('At least 1×')
    expect(message('risk.account_equity_usd', '0')).toBe('More than 0 USD')
    expect(message('risk.margin_budget_per_trade', '101')).toBe('At most 100%')
    expect(boundMessage(specOf('risk.margin_budget_per_trade'), 'gt')).toBe('More than 0%')
  })

  it('check whole numbers and the risk cap', () => {
    expect(message('waves.beam_width', '2.5')).toBe('Enter a whole number')
    expect(message('waves.beam_width', 'abc')).toBe('Enter a whole number')
    expect(message('risk.max_leverage', 'abc')).toBe('Enter a number')
    const capped: ParseContext = { ...ctx, get: () => 0.01 }
    expect(parse(specOf('risk.risk_per_trade'), '1.5', capped)).toEqual({
      ok: false,
      error: 'At most your risk cap, 1%',
    })
  })

  it('read a grouped thousand in a whole-number field and refuse a decimal there', () => {
    expect(parse(specOf('copilot.max_messages_per_user_per_day'), '1,000', ctx)).toEqual({
      ok: true,
      value: 1000,
    })
    for (const text of ['1,5', '0,055', '2,50'])
      expect(parse(specOf('waves.beam_width'), text, ctx)).toEqual({
        ok: false,
        error: 'Enter a whole number',
      })
    const age = specOf('gaps.fvg_max_age_bars')
    expect(parse(age, { '15m': '1,000' }, ctx)).toEqual({ ok: true, value: { '15m': 1000 } })
  })

  it('refuse a space inside a decimal number', () => {
    expect(parse(specOf('risk.fee_per_side'), '0 055', ctx).ok).toBe(false)
  })

  it('allow an empty equity and refuse an empty leverage', () => {
    expect(parse(specOf('risk.account_equity_usd'), '', ctx)).toEqual({ ok: true, value: null })
    expect(message('risk.max_leverage', '')).toBe('Enter a number')
  })

  it('check the sensitivity pattern, dates and quiet hours', () => {
    const sens = specOf('swings.sensitivity')
    expect(parse(sens, { '1w': ['35%', '20%', 'ten'] }, ctx).ok).toBe(false)
    expect(parse(sens, { '1w': ['35%', '20%', '2.5atr'] }, ctx).ok).toBe(true)
    expect(parse(specOf('data.backfill_start'), '2017-13-01', ctx).ok).toBe(false)
    const quiet = specOf('alerts.quiet_hours')
    expect(parse(quiet, { on: true, from: '23:00', to: '23:00' }, ctx)).toEqual({
      ok: false,
      error: 'Start and end must differ',
    })
    expect(parse(quiet, { on: false, from: '23:00', to: '07:00' }, ctx)).toEqual({
      ok: true,
      value: null,
    })
  })
})
