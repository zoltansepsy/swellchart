/** The rules of the text check, over what `collect` found on a page (README, "Visual tests"). */

export type Box = [number, number, number, number]

export interface PageText {
  text: string
  /** Texts of one unit are the lines of one text: they are not compared with each other. */
  unit: number
  /** The glyphs, whether they are scrolled into view or not. */
  box: Box
  /** The whole line, leading included. */
  line: Box
  /** The part of the glyphs that shows now, or null when scrolled away. */
  visible: Box | null
  size: number
  /** It ends outside its clipping parent or its canvas. */
  cut: boolean
  canvas: boolean
  /** Which canvas drew it; null on the page. */
  layer: number | null
  axis: boolean
  /** A wave number of the main count. */
  wave: boolean
  /** A `dt`, a column or row head, or its element names the number. */
  labelled: boolean
}

export interface TextPage {
  items: PageText[]
  width: number
  scrollWidth: number
}

export const RULES = ['R1', 'R2', 'R3', 'R4', 'R5'] as const
export type Rule = (typeof RULES)[number]

export interface Finding {
  rule: Rule
  /** Which texts, without sizes or places, for the known list. Empty for R4 and R5. */
  what: string
  /** One line that says what is wrong. */
  message: string
  boxes: Box[]
}

/**
 * The known list, or what one story and width add to it. A key is "story@width R1: «A» × «B»" (the
 * same for R2 and R3 with one text), or "story@width R4" for the rules that are only counted. The
 * value says how often it is found.
 */
export type Known = Record<string, number>

const round = Math.round
const name = (t: PageText) => `"${t.text.length > 40 ? `${t.text.slice(0, 39)}…` : t.text}"`
const at = (b: Box) => `at (${round(b[0])}, ${round(b[1])})`
const near = (a: Box, b: Box) => a.every((v, i) => Math.abs(v - b[i]!) <= 1)
const quoted = (t: PageText) => `«${t.text}»`

/**
 * A chart draws some texts on two canvases (a base and a top layer): one of the two is dropped. The
 * same text twice on one canvas, or on the page, is two texts on each other.
 */
function unique(items: readonly PageText[]): PageText[] {
  const seen = new Map<string, { box: Box; layers: Set<number> }[]>()
  return items.filter((item) => {
    if (item.layer === null) return true
    let same = seen.get(item.text)
    if (!same) seen.set(item.text, (same = []))
    const twin = same.find((t) => !t.layers.has(item.layer!) && near(t.box, item.box))
    if (twin) twin.layers.add(item.layer)
    else same.push({ box: item.box, layers: new Set([item.layer]) })
    return !twin
  })
}

/** R1: the visible boxes of two texts overlap by more than 1 px across and 1.5 px down. */
function touching(items: readonly PageText[]): Finding[] {
  const found: Finding[] = []
  const seen = items.filter((i) => i.visible).sort((a, b) => a.visible![0] - b.visible![0])
  seen.forEach((a, n) => {
    const p = a.visible!
    for (let m = n + 1; m < seen.length; m++) {
      const b = seen[m]!
      const q = b.visible!
      if (q[0] >= p[2] - 1) break
      if (a.unit === b.unit) continue
      const x = Math.min(p[2], q[2]) - Math.max(p[0], q[0])
      const y = Math.min(p[3], q[3]) - Math.max(p[1], q[1])
      if (x <= 1 || y <= 1.5) continue
      const where: Box = [Math.max(p[0], q[0]), Math.max(p[1], q[1]), 0, 0]
      found.push({
        rule: 'R1',
        what: [quoted(a), quoted(b)].sort().join(' × '),
        message: `${name(a)} touches ${name(b)} by ${round(x)}×${round(y)} px ${at(where)}`,
        boxes: [p, q],
      })
    }
  })
  return found
}

/** A word of three letters on the same line at most 12 px away, or right above, edge to edge. */
function named(number: PageText, words: readonly PageText[]): boolean {
  const a = number.line
  return words.some(({ line: b }) => {
    const overlap = Math.min(a[3], b[3]) - Math.max(a[1], b[1])
    const sameLine = overlap >= Math.min(a[3] - a[1], b[3] - b[1]) / 2
    if (sameLine && Math.max(b[0] - a[2], a[0] - b[2]) <= 12) return true
    const gap = a[1] - b[3]
    const edge = Math.abs(a[0] - b[0]) <= 1 || Math.abs(a[2] - b[2]) <= 1
    return gap >= -1.5 && gap <= 6 && edge
  })
}

export function findings({ items, width, scrollWidth }: TextPage): Finding[] {
  const texts = unique(items)
  const words = texts.filter((t) => /\p{L}{3}/u.test(t.text))
  const one = (rule: Rule, t: PageText, wrong: string): Finding => ({
    rule,
    what: rule === 'R4' ? '' : quoted(t),
    message: `${name(t)} ${wrong} ${at(t.box)}`,
    boxes: [t.box],
  })
  const found = touching(texts)
  for (const t of texts) {
    if (t.cut) found.push(one('R2', t, 'is cut off'))
    const lonely = /\d/.test(t.text) && !/\p{L}/u.test(t.text)
    // On the canvas only the axes and the wave numbers need no name; on the page, the markup's.
    const excused = t.axis || (t.canvas ? t.wave : t.labelled)
    if (lonely && !excused && !named(t, words)) found.push(one('R3', t, 'stands alone'))
    if (t.size < 11.9) found.push(one('R4', t, `is ${+t.size.toFixed(1)} px, under 12,`))
  }
  if (scrollWidth > width)
    found.push({
      rule: 'R5',
      what: '',
      message: `the page scrolls sideways: ${scrollWidth} px in a ${width} px window`,
      boxes: [],
    })
  return found.sort((a, b) => a.rule.localeCompare(b.rule) || a.message.localeCompare(b.message))
}

const entry = (where: string, f: Finding) => `${where} ${f.rule}${f.what ? `: ${f.what}` : ''}`

/** The findings of one story and width as entries of the known list. */
export function entries(where: string, found: readonly Finding[]): Known {
  const list: Known = {}
  for (const f of found) list[entry(where, f)] = (list[entry(where, f)] ?? 0) + 1
  return list
}

export interface Difference {
  /** One line each; empty when the findings are the known ones. */
  problems: string[]
  /** What the known list does not have: these get a box in the picture. */
  fresh: Finding[]
}

/**
 * Holds the findings of one story and width against the known list. A text or pair the list does
 * not have, or has less often, is new, however many others are gone.
 */
export function compare(where: string, found: readonly Finding[], known: Known): Difference {
  const now = entries(where, found)
  const rose = Object.keys(now).filter((key) => now[key]! > (known[key] ?? 0))
  if (rose.length > 0) {
    const problems = rose.sort().flatMap((key) => {
      const all = found.filter((f) => entry(where, f) === key)
      return [
        `NEW ${key} (found ${now[key]}, known ${known[key] ?? 0})`,
        ...all.map((f) => `  ${where}: ${f.message}`),
      ]
    })
    return { problems, fresh: found.filter((f) => rose.includes(entry(where, f))) }
  }
  const gone = Object.keys(known).filter(
    (key) => key.startsWith(`${where} `) && known[key]! > (now[key] ?? 0),
  )
  const problems = gone.length
    ? [
        `${where}: fewer is good. Run \`pnpm visual:text:update\` and commit the list. Gone:`,
        ...gone.map((key) => `  ${key} (found ${now[key] ?? 0}, known ${known[key]})`),
      ]
    : []
  return { problems, fresh: [] }
}

export interface Update {
  list: Known
  /** What to print: every entry that is new or found more often, and the totals. */
  report: string[]
}

/**
 * The known list after a run: the entries of each story and width that ran are replaced, and those
 * of stories that no longer exist are dropped.
 */
export function update(
  old: Known,
  ran: ReadonlyMap<string, Known>,
  exists: (story: string) => boolean,
): Update {
  const list: Known = {}
  for (const [key, n] of Object.entries(old)) {
    const where = key.split(' ')[0]!
    if (!ran.has(where) && exists(where.split('@')[0]!)) list[key] = n
  }
  for (const found of ran.values()) Object.assign(list, found)
  const report: string[] = []
  let added = 0
  let removed = 0
  for (const key of Object.keys(list).sort()) {
    const more = list[key]! - (old[key] ?? 0)
    if (more <= 0) continue
    added += more
    report.push(`added ${more} × ${key}`)
  }
  for (const [key, n] of Object.entries(old)) removed += Math.max(0, n - (list[key] ?? 0))
  report.push(`text-known.json: ${added} findings added, ${removed} removed`)
  return { list, report }
}

/**
 * The file: keys sorted, one entry a line and a blank line between stories, so that changes to
 * different screens merge and a reviewer can read what was added.
 */
export function serialize(list: Known): string {
  let last = ''
  const lines = Object.keys(list)
    .sort()
    .map((key) => {
      const where = key.split(' ')[0]!
      const gap = last && where !== last ? '\n' : ''
      last = where
      return `${gap}  ${JSON.stringify(key)}: ${list[key]}`
    })
  return `{\n${lines.join(',\n')}\n}\n`
}
