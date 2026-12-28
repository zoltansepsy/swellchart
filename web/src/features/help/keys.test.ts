import { describe, expect, it } from 'vitest'

import { KEY_BINDINGS, shortcutFor } from '@/app/useShortcuts'
import { chartKeyAction } from '@/features/chart/keyboard'
import { appKeys, chartKeys } from './keys'

const press = (key: string, shiftKey = false) => new KeyboardEvent('keydown', { key, shiftKey })

describe('the keyboard list', () => {
  it('names every key the app listens to, and each one does something', () => {
    const { timeframes, cycle, overlays, help } = KEY_BINDINGS
    const keys = [...timeframes, ...Object.keys(cycle), ...Object.keys(overlays), help]
    for (const key of keys) expect(shortcutFor(press(key)), key).not.toBeNull()
    const listed = appKeys()
      .map((line) => line.keys)
      .join(' ')
    for (const key of [timeframes[0], timeframes.at(-1)!, ...Object.keys(cycle), help]) {
      expect(listed).toContain(key)
    }
    for (const key of Object.keys(overlays)) expect(listed).toContain(key.toUpperCase())
  })

  it.each([
    ['cursor', 'ArrowLeft', false],
    ['pan', 'ArrowRight', true],
    ['zoom', '+', false],
    ['zoom', '-', false],
    ['home', 'Home', false],
    ['end', 'End', false],
    ['escape', 'Escape', false],
  ] as const)('lists %s as the chart does it with %s', (type, key, shift) => {
    expect(chartKeyAction(press(key, shift))?.type).toBe(type)
    expect(chartKeys[type].keys).not.toBe('')
  })
})
