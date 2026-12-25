// @vitest-environment node
/// <reference types="node" />
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * The chart, Lightweight Charts and the live price streams (about 70 kB gzipped) are reached only
 * through the chart route's lazy import. This follows the static imports from main.tsx (stopping
 * at dynamic import(), and ignoring `import type`) and fails if it reaches any of them: a static
 * import from anywhere in the shell (auth, copilot, hooks, pwa…) would put them in the main bundle.
 */
const ROOT = join(import.meta.dirname, '..')
const ENTRY = join(ROOT, 'main.tsx')
const FORBIDDEN_DIRS = [
  'features/chart',
  'features/prices',
  'features/gaps/chart',
  'features/gaps/stats',
  'features/pivots/chart',
  'features/mtf',
  'features/plans',
  'features/roadmap',
  'features/copilot/panel',
  'features/backtests',
  'features/news',
  'features/matches/review',
  'features/account/chart',
  'features/context',
].map((d) => join(ROOT, d) + '/')
/**
 * Single files the shell does without: it needs how old figures are, not every status text, and
 * the command palette's list only once it is opened.
 */
const FORBIDDEN_FILES = [
  'features/account/statusText.ts',
  'components/CommandPalette.tsx',
  'components/ui/command.tsx',
].map((f) => join(ROOT, f))

const STATIC_IMPORT =
  /^(?:import|export)\s+(?!type\b)(?:[\w*${},\s]|\n)*?\bfrom\s*['"]([^'"]+)['"]|^import\s*['"]([^'"]+)['"]/gm

export function staticImports(source: string): string[] {
  return [...source.matchAll(STATIC_IMPORT)].map((m) => (m[1] ?? m[2])!)
}

function resolve(from: string, spec: string, has: (f: string) => boolean): string | null {
  const base = spec.startsWith('@/')
    ? join(ROOT, spec.slice(2))
    : spec.startsWith('.')
      ? join(dirname(from), spec)
      : null
  if (!base) return null
  for (const candidate of [
    base,
    `${base}.ts`,
    `${base}.tsx`,
    join(base, 'index.ts'),
    join(base, 'index.tsx'),
  ]) {
    if (/\.(ts|tsx)$/.test(candidate) && has(candidate)) return candidate
  }
  return null
}

/** The first chain of files from the entry to a forbidden module, or null. */
export function findLeak(
  entry: string,
  read: (f: string) => string = (f) => readFileSync(f, 'utf8'),
  has: (f: string) => boolean = existsSync,
): string[] | null {
  const seen = new Set<string>()
  const walk = (file: string, chain: string[]): string[] | null => {
    if (seen.has(file)) return null
    seen.add(file)
    for (const spec of staticImports(read(file))) {
      if (
        spec === 'cmdk' ||
        spec === 'lightweight-charts' ||
        spec.startsWith('lightweight-charts/') ||
        spec.startsWith('@visx/') ||
        spec === 'react-markdown' ||
        spec === 'remark-gfm'
      ) {
        return [...chain, spec]
      }
      const target = resolve(file, spec, has)
      if (!target) continue
      if (FORBIDDEN_DIRS.some((d) => target.startsWith(d)) || FORBIDDEN_FILES.includes(target)) {
        return [...chain, relative(ROOT, target)]
      }
      const leak = walk(target, [...chain, relative(ROOT, target)])
      if (leak) return leak
    }
    return null
  }
  return walk(entry, [relative(ROOT, entry)])
}

describe('bundle boundaries', () => {
  it('keeps the chart, the copilot panel, the palette and the status texts out of the main bundle', () => {
    expect(findLeak(ENTRY)).toBeNull()
  })

  it('follows imports through the whole shell, and catches a leak with its chain', () => {
    const files: Record<string, string> = {
      [ENTRY]: `import { Shell } from '@/app/Shell'\nimport('@/features/chart/ChartScreen')`,
      [join(ROOT, 'app/Shell.tsx')]: `import {\n  Drawer,\n} from '@/features/copilot/Drawer'`,
      [join(ROOT, 'features/copilot/Drawer.tsx')]:
        `import { ChartController } from '@/features/chart/controller'`,
      [join(ROOT, 'features/chart/controller.ts')]: '',
    }
    const leak = findLeak(
      ENTRY,
      (f) => files[f] ?? '',
      (f) => f in files,
    )
    expect(leak).toEqual([
      'main.tsx',
      'app/Shell.tsx',
      'features/copilot/Drawer.tsx',
      'features/chart/controller.ts',
    ])
  })

  it('ignores type-only imports and dynamic imports', () => {
    expect(
      staticImports(
        `import type { A } from '@/features/chart/x'\nexport type { B } from 'y'\nimport('@/features/chart/z')`,
      ),
    ).toEqual([])
    expect(
      staticImports(`import { type A, b } from '@/x'\nexport * from './y'\nimport './side'`),
    ).toEqual(['@/x', './y', './side'])
  })

  it('finds the router import it allows', () => {
    const router = readFileSync(join(ROOT, 'app/router.tsx'), 'utf8')
    expect(router).toMatch(/import\(['"]@\/features\/chart\/ChartScreen['"]\)/)
  })
})
