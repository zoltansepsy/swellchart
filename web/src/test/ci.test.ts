// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from 'node:fs'

import { describe, expect, it } from 'vitest'

const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')

describe('Playwright image', () => {
  const pkg = JSON.parse(read('../../package.json')) as {
    devDependencies: Record<string, string>
  }
  const version = pkg.devDependencies['@playwright/test']!

  it('pins @playwright/test to an exact version', () => {
    expect(version).toMatch(/^\d+\.\d+\.\d+$/)
  })

  it('is the image the CI visual job runs in', () => {
    expect(read('../../../.github/workflows/ci.yml')).toContain(
      `mcr.microsoft.com/playwright:v${version}-noble`,
    )
  })
})
