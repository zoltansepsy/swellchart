// `pnpm bundle:check`, after `pnpm build`: what every visit downloads before the app can run, gzipped:
// the entry script and its `modulepreload` files, and the stylesheets named in dist/index.html.
// Fails above the budget, and when the build has more hashed files than the service worker keeps.
// `node scripts/bundle-size.mjs <dir>` measures another build.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { gzipSync } from 'node:zlib'

/** kB (1000 bytes) gzipped, a little above the measured size. Raise it on purpose, with the reason. */
// styles 22 (#152): the phone chart's own layout of rows.
const BUDGET = { scripts: 300, styles: 22 }

const dir = process.argv[2] ?? 'dist'
const html = readFileSync(join(dir, 'index.html'), 'utf8')

const tags = (name) => [...html.matchAll(new RegExp(`<${name}\\b[^>]*>`, 'g'))].map((m) => m[0])
const attribute = (tag, name) => new RegExp(`\\s${name}="([^"]*)"`).exec(tag)?.[1]

const scripts = [
  ...tags('script').map((t) => attribute(t, 'src')),
  ...tags('link')
    .filter((t) => attribute(t, 'rel') === 'modulepreload')
    .map((t) => attribute(t, 'href')),
].filter(Boolean)
const styles = tags('link')
  .filter((t) => attribute(t, 'rel') === 'stylesheet')
  .map((t) => attribute(t, 'href'))
if (scripts.length === 0 || styles.length === 0) {
  console.error(`No script or stylesheet found in ${dir}/index.html`)
  process.exit(1)
}

let failed = false
for (const [kind, files] of Object.entries({ scripts, styles })) {
  let total = 0
  for (const file of files) {
    const size = gzipSync(readFileSync(join(dir, file))).length / 1000
    total += size
    console.log(`  ${file}  ${size.toFixed(1)} kB`)
  }
  const over = total > BUDGET[kind]
  failed ||= over
  console.log(
    `${kind}: ${total.toFixed(1)} kB gzip, budget ${BUDGET[kind]} kB${over ? ' — OVER' : ''}`,
  )
}
// The worker drops its oldest file past the limit: a build has to fit, or a member who opens every
// screen loses the files the app starts with.
const kept = Number(/MAX_ASSETS = (\d+)/.exec(readFileSync(join(dir, 'sw.js'), 'utf8'))?.[1])
const built = readdirSync(join(dir, 'assets')).length
const fits = built <= kept
failed ||= !fits
console.log(`files: ${built}, the service worker keeps ${kept}${fits ? '' : ' — OVER'}`)
process.exit(failed ? 1 : 0)
