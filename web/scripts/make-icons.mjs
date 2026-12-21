// Renders the app icons (PNG) from the SVGs with Playwright's Chromium.
// Run it in the Playwright image, so the output is the same everywhere:
//   sh scripts/playwright-docker.sh node scripts/make-icons.mjs
import { readFileSync } from 'node:fs'
import { chromium } from '@playwright/test'

const icons = [
  ['public/favicon.svg', 'public/icons/icon-192.png', 192],
  ['public/favicon.svg', 'public/icons/icon-512.png', 512],
  ['public/icons/maskable.svg', 'public/icons/icon-maskable-512.png', 512],
  ['public/icons/maskable.svg', 'public/icons/apple-touch-icon.png', 180],
]

const browser = await chromium.launch()
const page = await browser.newPage()
for (const [source, target, size] of icons) {
  const svg = readFileSync(source, 'utf8').replace(
    '<svg ',
    `<svg width="${size}" height="${size}" `,
  )
  await page.setViewportSize({ width: size, height: size })
  await page.setContent(`<body style="margin:0;background:transparent">${svg}</body>`)
  await page.screenshot({
    path: target,
    omitBackground: true,
    clip: { x: 0, y: 0, width: size, height: size },
  })
  console.log(`${target} (${size}px)`)
}
await browser.close()
