/* Writes the known list after `pnpm visual:text:update`. */
import { readFileSync, writeFileSync } from 'node:fs'

import type { Reporter, TestCase, TestResult } from '@playwright/test/reporter'

import type { Counts } from './rules.ts'

const LIST = new URL('../text-known.json', import.meta.url)
const INDEX = new URL('../../storybook-static/index.json', import.meta.url)

export default class KnownList implements Reporter {
  private readonly seen = new Map<string, Counts>()

  onTestEnd(test: TestCase, result: TestResult) {
    const texts = result.annotations.find((a) => a.type === 'texts')?.description
    if (result.status === 'passed' && texts) this.seen.set(test.title, JSON.parse(texts) as Counts)
  }

  onEnd() {
    if (!process.env.TEXT_UPDATE) return
    const read = (url: URL): unknown => JSON.parse(readFileSync(url, 'utf8'))
    const stories = (read(INDEX) as { entries: Record<string, unknown> }).entries
    // A run of a few stories changes only theirs.
    const list = { ...(read(LIST) as Record<string, Counts>), ...Object.fromEntries(this.seen) }
    const entries = Object.entries(list)
      .filter(([key, n]) => key.split('@')[0]! in stories && Object.keys(n).length > 0)
      .sort(([a], [b]) => (a < b ? -1 : 1))
    // One story and width a line, so that two changes rarely meet.
    const lines = entries.map(([key, n]) => `  ${JSON.stringify(key)}: ${JSON.stringify(n)}`)
    writeFileSync(LIST, `{\n${lines.join(',\n')}\n}\n`)
  }
}
