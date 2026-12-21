// @vitest-environment node
/// <reference types="node" />
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * The chart, Lightweight Charts and the live price streams (about 60 kB gzipped) are reached only
 * through the chart route's lazy import. A static import of any of them from the shell, the
 * stores or the shared libraries would put them in the main bundle.
 */
const ROOT = join(import.meta.dirname, '..')
const GUARDED = ['app', 'components', 'stores', 'lib', 'features/live', 'features/instruments']
const FORBIDDEN =
  /(?:from|import)\s*\(?\s*['"](lightweight-charts|@\/features\/chart\/|@\/features\/prices\/)/

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return files(path)
    return /\.(ts|tsx)$/.test(name) ? [path] : []
  })
}

describe('bundle boundaries', () => {
  it('keeps the chart out of the main bundle', () => {
    const offenders: string[] = []
    for (const dir of GUARDED) {
      for (const file of files(join(ROOT, dir))) {
        if (/\.(test|stories)\.tsx?$/.test(file)) continue
        const text = readFileSync(file, 'utf8')
        for (const line of text.split('\n')) {
          if (!FORBIDDEN.test(line)) continue
          // The route's lazy import is the one way in.
          if (
            file.endsWith('app/router.tsx') &&
            /import\(['"]@\/features\/chart\/ChartScreen['"]\)/.test(line)
          )
            continue
          offenders.push(`${relative(ROOT, file)}: ${line.trim()}`)
        }
      }
    }
    expect(offenders).toEqual([])
  })

  it('finds the router import it allows', () => {
    const router = readFileSync(join(ROOT, 'app/router.tsx'), 'utf8')
    expect(router).toMatch(/import\(['"]@\/features\/chart\/ChartScreen['"]\)/)
  })
})
