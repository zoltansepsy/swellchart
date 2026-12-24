// `pnpm perf:load`, after `pnpm build`: serves the build as the host does (HTTP/2, gzip, the app's
// page for any path) and measures /sign-in with Lighthouse, in Playwright's Chromium. Prints the median and
// the spread of each figure. With several builds (`node scripts/lighthouse.mjs dist-a dist-b`) the
// runs take turns, so that a busy machine slows them alike. PERF_RUNS sets the runs (default 5).
// The signed-in screens are measured by `E2E_LIGHTHOUSE=1 pnpm e2e` (README, "Load time").
import { spawn } from 'node:child_process'

import { chromium } from '@playwright/test'

import {
  ACCEPT_OWN_CERTIFICATE,
  LIGHTHOUSE,
  THROTTLING,
  lighthouse,
  summary,
} from './lighthouse-run.mjs'

const dirs = process.argv.slice(2)
if (dirs.length === 0) dirs.push('dist')
const runs = Number(process.env.PERF_RUNS ?? 5)
const DEBUG_PORT = 9333

const builds = dirs.map((dir, i) => ({ dir, port: 4180 + i, results: [] }))
const servers = builds.map(({ dir, port }) =>
  spawn('node', ['scripts/serve-static.mjs', dir, String(port), '--app', '--h2'], {
    stdio: 'inherit',
  }),
)

try {
  await new Promise((done) => setTimeout(done, 1500))
  console.log(`${LIGHTHOUSE}, mobile, ${THROTTLING} throttling, ${runs} runs of /sign-in`)
  for (let round = 0; round < runs; round++) {
    for (const build of builds) {
      const browser = await chromium.launch({
        args: [`--remote-debugging-port=${DEBUG_PORT}`, ACCEPT_OWN_CERTIFICATE],
      })
      try {
        const result = await lighthouse(`https://127.0.0.1:${build.port}/sign-in`, DEBUG_PORT)
        build.results.push(result)
        console.log(`  ${round + 1} ${build.dir} ${JSON.stringify(result)}`)
      } finally {
        await browser.close()
      }
    }
  }
  for (const { dir, results } of builds) console.log(`${dir} /sign-in: ${summary(results)}`)
} finally {
  for (const server of servers) server.kill()
}
