// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

interface Rule {
  source: string
  headers: { key: string; value: string }[]
}

const { headers } = JSON.parse(
  readFileSync(join(import.meta.dirname, '../../vercel.json'), 'utf8'),
) as { headers: Rule[] }

/** The Cache-Control a path gets. The sources used here are plain regular expressions. */
const cacheControl = (path: string) =>
  headers
    .filter((rule) => new RegExp(`^${rule.source}$`).test(path))
    .flatMap((rule) => rule.headers)
    .filter((header) => header.key === 'Cache-Control')
    .map((header) => header.value)

describe('vercel.json', () => {
  it('keeps the hashed files for a year, and the service worker never', () => {
    expect(cacheControl('/assets/index-abc123.js')).toEqual(['public, max-age=31536000, immutable'])
    expect(cacheControl('/sw.js')).toEqual(['no-cache'])
    expect(cacheControl('/index.html')).toEqual([])
    expect(cacheControl('/chart')).toEqual([])
  })
})
