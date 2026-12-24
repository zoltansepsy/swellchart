import { readFileSync } from 'node:fs'
import { SourceMap } from 'node:module'

import type { CDPSession } from '@playwright/test'

/** A V8 CPU profile, as `Profiler.stop` returns it. */
export interface CpuProfile {
  nodes: {
    id: number
    callFrame: { functionName: string; url: string; lineNumber: number; columnNumber: number }
  }[]
  samples?: number[]
  timeDeltas?: number[]
}

export const GROUPS = [
  'chart library',
  'our code',
  'React',
  'other libraries',
  'garbage collection',
  'native drawing and browser',
] as const
type Group = (typeof GROUPS)[number]

export async function record(cdp: CDPSession, during: () => Promise<number>) {
  await cdp.send('Profiler.enable')
  await cdp.send('Profiler.setSamplingInterval', { interval: 200 })
  await cdp.send('Profiler.start')
  const frames = await during()
  const { profile } = await cdp.send('Profiler.stop')
  return { frames, profile: profile as CpuProfile }
}

const maps = new Map<string, SourceMap | null>()

/** The source map of a built file, from the Storybook build on disk. */
function mapOf(url: string): SourceMap | null {
  if (!maps.has(url)) {
    let map: SourceMap | null = null
    try {
      const file = `storybook-static${new URL(url).pathname}.map`
      map = new SourceMap(JSON.parse(readFileSync(file, 'utf8')))
    } catch {
      // Not one of the build's files.
    }
    maps.set(url, map)
  }
  return maps.get(url)!
}

function place(frame: CpuProfile['nodes'][number]['callFrame']): { group: Group; where: string } {
  const { functionName, url, lineNumber, columnNumber } = frame
  if (functionName === '(garbage collector)') return { group: 'garbage collection', where: '' }
  // Built-ins such as fill and stroke, and the browser's own work, have no address.
  if (!url) return { group: 'native drawing and browser', where: '' }
  const entry = mapOf(url)?.findEntry(lineNumber, columnNumber)
  const source = entry && 'originalSource' in entry ? entry.originalSource : url
  const line = entry && 'originalLine' in entry ? entry.originalLine + 1 : lineNumber + 1
  const short = source.replace(/^.*node_modules\//, '').replace(/^(\.\.\/)+/, '')
  const where = `${short}:${line}`
  if (/lightweight-charts|fancy-canvas/.test(source)) return { group: 'chart library', where }
  if (/node_modules\/(\.pnpm\/)?(react|react-dom|scheduler)[@/]/.test(source))
    return { group: 'React', where }
  if (/node_modules|storybook/.test(source)) return { group: 'other libraries', where }
  return { group: 'our code', where }
}

/** Self time per frame, in ms, of everything but waiting: by group, and the 25 largest functions. */
export function breakdown(profile: CpuProfile, frames: number) {
  const self = new Map<number, number>()
  profile.samples?.forEach((id, i) => {
    // A sample's delta is the time since the one before it; it is counted to this sample.
    self.set(id, (self.get(id) ?? 0) + Math.max(0, profile.timeDeltas?.[i] ?? 0))
  })
  const groups = Object.fromEntries(GROUPS.map((g) => [g, 0])) as Record<Group, number>
  const functions = new Map<string, number>()
  for (const node of profile.nodes) {
    const time = (self.get(node.id) ?? 0) / 1000 / frames
    const name = node.callFrame.functionName || '(anonymous)'
    if (time === 0 || name === '(idle)') continue
    const { group, where } = place(node.callFrame)
    groups[group] += time
    const key = `${group}: ${name} ${where}`.trim()
    functions.set(key, (functions.get(key) ?? 0) + time)
  }
  const top = [...functions].sort((a, b) => b[1] - a[1]).slice(0, 25)
  const total = Object.values(groups).reduce((a, b) => a + b, 0)
  return { total, groups, top }
}
