/*
 * Opens every story and fails when texts touch, are cut, stand alone or are too small (README,
 * "Visual tests"). `text-known.json` holds what is found today; nothing may join it unnoticed.
 */
import { readFileSync } from 'node:fs'

import { expect, test, type Page, type TestInfo } from '@playwright/test'

import { openStory } from './helpers.ts'
import { collect } from './text/collect.ts'
import { oldWords } from './text/old-words.ts'
import { record } from './text/record.ts'
import { compare, entries, findings, type Finding, type Known } from './text/rules.ts'

interface Story {
  id: string
  type: string
  tags?: string[]
}

const read = (path: string): unknown =>
  JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'))
const stories = Object.values(
  (read('../storybook-static/index.json') as { entries: Record<string, Story> }).entries,
).filter((entry) => entry.type === 'story')
const known = read('./text-known.json') as Known
const update = !!process.env.TEXT_UPDATE

const HEIGHTS: Record<number, number> = {
  360: 780,
  390: 844,
  768: 1024,
  1280: 800,
  1440: 900,
  1920: 1080,
}
const EVERY_STORY = [390, 1440]
/** Stories that force the desktop layout: the app never shows it in a phone's window. */
const DESKTOP_ONLY = 'desktop-only'
/** Stories of the phone's layout: the app never shows it in a wide window. */
const PHONE_ONLY = 'phone-only'
/** The dense chart stories are also looked at here, and zoomed in and out. */
const DENSE_ONLY = [360, 768, 1280, 1920]
/** These write a new number every second: they are looked at as they first appear. */
const TICKING = ['live-liveprice--ticking']
/** Presses of the chart's zoom key. */
const ZOOM = { 'zoomed-in': '+++', 'zoomed-out': '---' }

interface Case {
  key: string
  story: string
  width: number
  zoom?: keyof typeof ZOOM
}
const cases: Case[] = stories.flatMap(({ id, tags }) => {
  const dense = id.startsWith('chart-dense--')
  const at = (width: number): Case => ({ key: `${id}@${width}`, story: id, width })
  if (!dense)
    return EVERY_STORY.filter((w) => !tags?.includes(w > 390 ? PHONE_ONLY : DESKTOP_ONLY)).map(at)
  return [
    ...[...EVERY_STORY, ...DENSE_ONLY].map(at),
    ...EVERY_STORY.flatMap((width) =>
      (['zoomed-in', 'zoomed-out'] as const).map((zoom) => ({
        key: `${id}@${width}-${zoom}`,
        story: id,
        width,
        zoom,
      })),
    ),
  ]
})

/**
 * Waits until nothing has changed or loaded for `still` ms and no chart is still getting ready, or
 * gives up after `most` ms: a loading state never gets ready, and a ticking story never gets quiet.
 */
async function quiet(page: Page, { still, most }: { still: number; most: number }) {
  await page.evaluate(
    async ({ still, most }) => {
      await document.fonts.ready
      const state = () => `${window.__changes} ${performance.getEntriesByType('resource').length}`
      const start = performance.now()
      let last = state()
      let since = start
      while (performance.now() - start < most) {
        await new Promise((resolve) => setTimeout(resolve, 50))
        const now = state()
        if (now !== last || document.querySelector('[data-chart-ready="false"]')) {
          last = now
          since = performance.now()
        } else if (performance.now() - since >= still) return
      }
    },
    { still, most },
  )
}

/** The first look waits for the page to load, the ones after it only for it to stay as it is. */
const FIRST = { still: 300, most: 6000 }
const AGAIN = { still: 150, most: 1000 }

/** The findings, once two looks in a row agree. */
async function look(page: Page, where: string): Promise<Finding[]> {
  let before = ''
  for (let i = 0; i < 6; i++) {
    await quiet(page, i === 0 ? FIRST : AGAIN)
    const found = findings(await page.evaluate(collect))
    const now = JSON.stringify(entries(where, found))
    if (now === before) return found
    before = now
  }
  throw new Error('The page does not hold still: two looks in a row never agreed')
}

/** A picture of the page with a box around every text that is at fault. */
async function picture(page: Page, found: Finding[], info: TestInfo) {
  await page.evaluate(
    (boxes) => {
      for (const [left, top, right, bottom] of boxes) {
        const mark = document.createElement('div')
        mark.style.cssText = `position:absolute;left:${left}px;top:${top}px;width:${right - left}px;height:${bottom - top}px;outline:1px solid #ff00d4;z-index:2147483647;pointer-events:none`
        document.body.append(mark)
      }
    },
    found.flatMap((f) => f.boxes),
  )
  const path = info.outputPath('texts.png')
  await page.screenshot({ path, fullPage: true })
  await info.attach('texts', { path, contentType: 'image/png' })
  return path
}

test('the known list names only stories that exist', () => {
  const keys = new Set(cases.map((c) => c.key))
  const stale = Object.keys(known).filter((key) => !keys.has(key.split(' ')[0]!))
  expect(update ? [] : stale).toEqual([])
})

for (const { key, story, width, zoom } of cases) {
  test(key, async ({ page }, info) => {
    await page.setViewportSize({ width, height: HEIGHTS[width]! })
    // No exchange, API or other host: stories have their data, and a run must not depend on one.
    await page.route(
      (url) => url.hostname !== '127.0.0.1',
      (route) => route.abort(),
    )
    await page.routeWebSocket(/.*/, () => {})
    await page.addInitScript(record)
    if (TICKING.includes(story))
      await page.addInitScript(() => {
        window.setInterval = (() => 0) as unknown as typeof window.setInterval
      })
    await openStory(page, story)
    await page.addStyleTag({
      content: '*{animation:none!important;transition:none!important;caret-color:transparent}',
    })
    await expect(page.locator('body'), 'the story did not render').not.toHaveClass(
      /sb-show-errordisplay/,
    )
    if (zoom) {
      await quiet(page, FIRST)
      await page.locator('[aria-roledescription="chart"]').focus()
      for (const press of ZOOM[zoom]) {
        await page.keyboard.press(press)
        // The chart zooms from the spacing it has drawn, and then moves its view to make room for
        // the labels. A press that lands before both are done ends at another view, run by run.
        await quiet(page, AGAIN)
      }
    }
    const found = await look(page, key)
    info.annotations.push({ type: 'texts', description: JSON.stringify(entries(key, found)) })
    const { items } = await page.evaluate(collect)
    expect(oldWords(story, items), 'old names (visual/text/old-words.ts)').toEqual([])
    if (update) return
    const { problems, fresh } = compare(key, found, known)
    if (problems.length === 0) return
    const shot = fresh.length ? `\nPicture: ${await picture(page, fresh, info)}` : ''
    throw new Error(`${problems.join('\n')}${shot}`)
  })
}
