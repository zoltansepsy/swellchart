// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { describe, expect, it } from 'vitest'

import { EXAMPLES } from '@/features/help/examples'
import { SCORE_LABELS } from '@/features/help/scoreLabels'
import { TERM_TEXTS } from '@/features/help/termTexts'
import { label, shortLabel, TERMS, type TermKey } from '@/features/help/terms'

const keys = Object.keys(TERMS) as TermKey[]

/** Every text a person can read from these files, with where it stands. */
const texts: [string, string][] = [
  ...keys.flatMap((key): [string, string][] => [
    [`${key} label`, label(key)],
    [`${key} short label`, shortLabel(key)],
    [`${key} hint`, TERM_TEXTS[key].hint],
    [`${key} longer text`, TERM_TEXTS[key].more ?? ''],
  ]),
  ...Object.entries(EXAMPLES).map(([key, text]): [string, string] => [`${key} example`, text]),
  ...Object.entries(SCORE_LABELS).flatMap(([key, s]): [string, string][] => [
    [key, s.label],
    [`${key} technical name`, s.technical],
  ]),
]

// Spec: Words and hints. The allowed phrases are taken out before the search.
const NEVER = [
  'guaranteed',
  'safe',
  'will',
  'signal',
  'opportunity',
  'smart',
  'powerful',
  'easy money',
  'probability',
]
const ALLOWED = [/not a signal/gi, /signal line/gi, /not a probability/gi]
const MEASURED: TermKey = 'calibrated'

/** Keys no screen shows yet. Whoever builds the last screen empties this and removes it. */
const NOT_USED_YET = new Set<TermKey>(keys)

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name)
    if (entry.isDirectory()) return path.endsWith(join('features', 'help')) ? [] : sources(path)
    return /\.tsx?$/.test(entry.name) && !/\.(test|stories)\./.test(entry.name)
      ? [readFileSync(path, 'utf8')]
      : []
  })
}

describe('terms', () => {
  it('have a hint of at most 140 characters each', () => {
    const long = keys.filter((key) => {
      const { hint } = TERM_TEXTS[key]
      return hint.length === 0 || hint.length > 140
    })
    expect(long).toEqual([])
  })

  it('have exactly one text for each key', () => {
    expect(Object.keys(TERM_TEXTS).sort()).toEqual([...keys].sort())
  })

  it('use none of the words the app never says', () => {
    const found = texts.flatMap(([where, text]) => {
      const rest = ALLOWED.reduce((t, phrase) => t.replace(phrase, ''), text)
      return NEVER.filter(
        (word) =>
          new RegExp(`\\b${word}\\b`, 'i').test(rest) &&
          !(word === 'probability' && where.startsWith(MEASURED)),
      ).map((word) => `${where}: ${word}`)
    })
    expect(found).toEqual([])
  })

  it('name where each term is used, and point only at other terms', () => {
    for (const key of keys) {
      const { used, related = [] } = TERM_TEXTS[key]
      expect(used.length, key).toBeGreaterThan(0)
      expect(related, key).not.toContain(key)
      expect(
        related.filter((other) => !(other in TERMS)),
        key,
      ).toEqual([])
    }
  })

  it('are each used on a screen, or listed as not used yet', () => {
    const code = sources(fileURLToPath(new URL('../../', import.meta.url))).join('\n')
    const unused = keys.filter(
      (key) =>
        !NOT_USED_YET.has(key) &&
        !new RegExp(`(term=|label\\(|shortLabel\\(|unit\\()["']${key}["']`).test(code),
    )
    expect(unused).toEqual([])
  })
})
