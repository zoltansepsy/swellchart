/* Writes the known list after `pnpm visual:text:update`, and says what it added. */
import { readFileSync, writeFileSync } from 'node:fs'

import type { Reporter, TestCase, TestResult } from '@playwright/test/reporter'

import { serialize, update, type Known } from './rules.ts'

const LIST = new URL('../text-known.json', import.meta.url)
const INDEX = new URL('../../storybook-static/index.json', import.meta.url)

export default class KnownList implements Reporter {
  /** By story and width. A run of a few stories changes only theirs. */
  private readonly ran = new Map<string, Known>()

  onTestEnd(test: TestCase, result: TestResult) {
    const texts = result.annotations.find((a) => a.type === 'texts')?.description
    if (result.status === 'passed' && texts) this.ran.set(test.title, JSON.parse(texts) as Known)
  }

  onEnd() {
    if (!process.env.TEXT_UPDATE) return
    const read = (url: URL): unknown => JSON.parse(readFileSync(url, 'utf8'))
    const stories = (read(INDEX) as { entries: Record<string, unknown> }).entries
    const { list, report } = update(read(LIST) as Known, this.ran, (id) => id in stories)
    writeFileSync(LIST, serialize(list))
    console.log(report.join('\n'))
  }
}
