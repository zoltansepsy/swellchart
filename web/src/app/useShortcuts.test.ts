import { renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { shortcutFor, useShortcuts } from '@/app/useShortcuts'
import { useUi } from '@/stores/ui'

beforeEach(() => useUi.setState(useUi.getInitialState(), true))

function key(init: KeyboardEventInit & { target?: EventTarget }): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, ...init })
  if (init.target) Object.defineProperty(event, 'target', { value: init.target })
  return event
}

describe('shortcutFor inside list widgets', () => {
  it.each(['listbox', 'combobox', 'menu'])('ignores G inside role=%s', (role) => {
    const host = document.createElement('div')
    host.setAttribute('role', role)
    const inner = document.createElement('span')
    host.append(inner)
    document.body.append(host)
    expect(shortcutFor(key({ key: 'g', target: inner }))).toBeNull()
    host.remove()
  })
})

describe('shortcutFor', () => {
  it.each(['1', '2', '3', '4', '5'])('key %s picks a timeframe', (k) => {
    expect(shortcutFor(key({ key: k }))).toEqual({ kind: 'timeframe', index: Number(k) - 1 })
  })

  it('matches digits by physical key too (AZERTY, numpad)', () => {
    expect(shortcutFor(key({ key: '&', code: 'Digit1' }))).toEqual({ kind: 'timeframe', index: 0 })
    expect(shortcutFor(key({ key: '3', code: 'Numpad3' }))).toEqual({ kind: 'timeframe', index: 2 })
    expect(shortcutFor(key({ key: '6' }))).toBeNull()
  })

  it('does not turn AltGr symbols into timeframes (AZERTY [ is AltGr+5)', () => {
    const event = key({ key: '[', code: 'Digit5', ctrlKey: true, altKey: true })
    event.getModifierState = (name) => name === 'AltGraph'
    expect(shortcutFor(event)).toEqual({ kind: 'cycle', step: -1 })
    const other = key({ key: '{', code: 'Digit4', ctrlKey: true, altKey: true })
    other.getModifierState = (name) => name === 'AltGraph'
    expect(shortcutFor(other)).toBeNull()
  })

  it('ignores numpad navigation keys (NumLock off)', () => {
    for (const [k, code] of [
      ['End', 'Numpad1'],
      ['ArrowDown', 'Numpad2'],
      ['ArrowLeft', 'Numpad4'],
    ]) {
      expect(shortcutFor(key({ key: k, code }))).toBeNull()
    }
  })

  it('maps [ ] G F', () => {
    expect(shortcutFor(key({ key: '[' }))).toEqual({ kind: 'cycle', step: -1 })
    expect(shortcutFor(key({ key: ']' }))).toEqual({ kind: 'cycle', step: 1 })
    expect(shortcutFor(key({ key: 'g' }))).toEqual({ kind: 'overlay', overlay: 'gaps' })
    expect(shortcutFor(key({ key: 'G' }))).toEqual({ kind: 'overlay', overlay: 'gaps' })
    expect(shortcutFor(key({ key: 'F' }))).toEqual({ kind: 'overlay', overlay: 'fvgs' })
    expect(shortcutFor(key({ key: 'x' }))).toBeNull()
  })

  it('ignores modified keys and composition', () => {
    expect(shortcutFor(key({ key: '1', ctrlKey: true }))).toBeNull()
    expect(shortcutFor(key({ key: '1', metaKey: true }))).toBeNull()
    expect(shortcutFor(key({ key: '1', altKey: true }))).toBeNull()
    expect(shortcutFor(key({ key: 'g', isComposing: true }))).toBeNull()
  })

  it('accepts [ typed with AltGr', () => {
    const event = key({ key: '[', ctrlKey: true, altKey: true })
    event.getModifierState = (name) => name === 'AltGraph'
    expect(shortcutFor(event)).toEqual({ kind: 'cycle', step: -1 })
  })

  it('ignores typing in fields', () => {
    for (const tag of ['input', 'textarea', 'select']) {
      const el = document.createElement(tag)
      expect(shortcutFor(key({ key: '1', target: el }))).toBeNull()
    }
    const editable = document.createElement('div')
    editable.setAttribute('contenteditable', 'true')
    const inner = document.createElement('span')
    editable.append(inner)
    expect(shortcutFor(key({ key: 'g', target: editable }))).toBeNull()
    expect(shortcutFor(key({ key: 'g', target: inner }))).toBeNull()
  })
})

describe('useShortcuts', () => {
  it('changes the store', () => {
    renderHook(() => useShortcuts())
    const press = (k: string) => window.dispatchEvent(key({ key: k }))
    press('3')
    expect(useUi.getState().timeframe).toBe('4h')
    press('g')
    press('f')
    expect(useUi.getState()).toMatchObject({ showGaps: false, showFvgs: false })
    useUi.getState().setScenarioOrder(['a', 'b'])
    press(']')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'a' })
    press(']')
    expect(useUi.getState().selection?.id).toBe('b')
    press('[')
    expect(useUi.getState().selection?.id).toBe('a')
  })
})
