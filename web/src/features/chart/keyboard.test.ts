import { describe, expect, it } from 'vitest'

import { chartKeyAction } from '@/features/chart/keyboard'

const key = (
  k: string,
  mods: Partial<Record<'shiftKey' | 'ctrlKey' | 'metaKey' | 'altKey', boolean>> = {},
) =>
  chartKeyAction({
    key: k,
    shiftKey: false,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    ...mods,
  })

describe('chartKeyAction', () => {
  it('maps every key', () => {
    expect(key('ArrowLeft')).toEqual({ type: 'cursor', step: -1 })
    expect(key('ArrowRight')).toEqual({ type: 'cursor', step: 1 })
    expect(key('+')).toEqual({ type: 'zoom', dir: 1 })
    expect(key('=')).toEqual({ type: 'zoom', dir: 1 })
    expect(key('-')).toEqual({ type: 'zoom', dir: -1 })
    expect(key('_')).toEqual({ type: 'zoom', dir: -1 })
    expect(key('Home')).toEqual({ type: 'home' })
    expect(key('End')).toEqual({ type: 'end' })
    expect(key('Escape')).toEqual({ type: 'escape' })
  })

  it('turns Shift+arrows into pan', () => {
    expect(key('ArrowLeft', { shiftKey: true })).toEqual({ type: 'pan', dir: -1 })
    expect(key('ArrowRight', { shiftKey: true })).toEqual({ type: 'pan', dir: 1 })
  })

  it('leaves browser shortcuts alone', () => {
    for (const mod of ['ctrlKey', 'metaKey', 'altKey'] as const) {
      expect(key('+', { [mod]: true })).toBeNull()
      expect(key('ArrowLeft', { [mod]: true })).toBeNull()
    }
  })

  it('ignores other keys, including the shell shortcuts', () => {
    for (const k of ['a', '1', '[', ']', 'g', 'f', 'Tab', 'Enter']) expect(key(k)).toBeNull()
  })
})
