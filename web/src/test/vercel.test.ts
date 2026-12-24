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

describe('vercel.json', () => {
  // The host sets a rule's headers on a 404 too: a browser that asked for a file of another build
  // would then remember "not found" for as long as the header says, past a rollback to that build.
  it('gives the hashed files no caching header of its own', () => {
    const cached = headers
      .filter((rule) => new RegExp(`^${rule.source}$`).test('/assets/index-abc123.js'))
      .flatMap((rule) => rule.headers)
      .filter((header) => header.key === 'Cache-Control')
    expect(cached).toEqual([])
  })
})
