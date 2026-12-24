// One Lighthouse run and what is read from its report, for `pnpm perf:load` and `e2e/lighthouse.spec.ts`.
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

// Not a dependency of the app: run at this exact version, so that numbers can be compared.
export const LIGHTHOUSE = 'lighthouse@13.9.1'

const run = promisify(execFile)

/** What a browser needs to accept the measuring server's certificate, made anew for each run. */
export const ACCEPT_OWN_CERTIFICATE = '--ignore-certificate-errors'

/**
 * `simulate` (the default) estimates a slow phone from a fast load; PERF_THROTTLING=devtools really
 * slows the network and the processor, and is the cross-check.
 */
export const THROTTLING = process.env.PERF_THROTTLING ?? 'simulate'

/** Mobile, performance only, against a browser already listening on `port`. */
export async function lighthouse(url, port, extra = []) {
  const { stdout } = await run(
    'corepack',
    [
      'pnpm',
      'dlx',
      LIGHTHOUSE,
      url,
      `--port=${port}`,
      '--only-categories=performance',
      `--throttling-method=${THROTTLING}`,
      '--output=json',
      '--quiet',
      ...extra,
    ],
    { maxBuffer: 64 * 1024 * 1024 },
  )
  const report = JSON.parse(stdout)
  if (report.runtimeError) throw new Error(report.runtimeError.message)
  const value = (id) => report.audits[id].numericValue
  const requests = report.audits['network-requests'].details.items
  return {
    score: Math.round(report.categories.performance.score * 100),
    fcp: value('first-contentful-paint'),
    lcp: value('largest-contentful-paint'),
    tbt: value('total-blocking-time'),
    cls: value('cumulative-layout-shift'),
    scripts:
      requests.filter((r) => r.resourceType === 'Script').reduce((n, r) => n + r.transferSize, 0) /
      1000,
    url: report.finalDisplayedUrl,
  }
}

/** "median (lowest–highest)" of every figure. */
export function summary(results) {
  const figure = (key, digits, unit = '') => {
    const sorted = results.map((r) => r[key]).sort((a, b) => a - b)
    const median = sorted[Math.floor(sorted.length / 2)]
    const [low, high] = [sorted[0], sorted.at(-1)]
    return `${median.toFixed(digits)}${unit} (${low.toFixed(digits)}–${high.toFixed(digits)})`
  }
  return [
    `score ${figure('score', 0)}`,
    `FCP ${figure('fcp', 0, ' ms')}`,
    `LCP ${figure('lcp', 0, ' ms')}`,
    `TBT ${figure('tbt', 0, ' ms')}`,
    `CLS ${figure('cls', 3)}`,
    `scripts ${figure('scripts', 1, ' kB')}`,
  ].join(', ')
}
