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
  /** One line that says what is wrong. */
  message: string
  boxes: Box[]
}

export type Counts = Partial<Record<Rule, number>>

const round = Math.round
const name = (t: PageText) => `"${t.text.length > 40 ? `${t.text.slice(0, 39)}…` : t.text}"`
const at = (b: Box) => `at (${round(b[0])}, ${round(b[1])})`
const near = (a: Box, b: Box) => a.every((v, i) => Math.abs(v - b[i]!) <= 1)

/** A canvas draws some texts twice (a base and a top layer): once is enough. */
function unique(items: readonly PageText[]): PageText[] {
  const seen = new Map<string, PageText[]>()
  return items.filter((item) => {
    const same = seen.get(item.text)
    if (!same) {
      seen.set(item.text, [item])
      return true
    }
    if (same.some((other) => near(other.box, item.box))) return false
    same.push(item)
    return true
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
  const one = (rule: Rule, t: PageText, what: string): Finding => ({
    rule,
    message: `${name(t)} ${what} ${at(t.box)}`,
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
      message: `the page scrolls sideways: ${scrollWidth} px in a ${width} px window`,
      boxes: [],
    })
  return found.sort((a, b) => a.rule.localeCompare(b.rule) || a.message.localeCompare(b.message))
}

export function counts(found: readonly Finding[]): Counts {
  const n: Counts = {}
  for (const { rule } of found) n[rule] = (n[rule] ?? 0) + 1
  return n
}

/**
 * What differs from the known list, one line each; empty when nothing does. The list holds numbers
 * only, so when a rule's number rose, all of its findings are named.
 */
export function compare(where: string, found: readonly Finding[], known: Counts = {}): string[] {
  const now = counts(found)
  return RULES.flatMap((rule) => {
    const have = now[rule] ?? 0
    const expected = known[rule] ?? 0
    if (have === expected) return []
    const head = `${where}: ${rule} found ${have}, known ${expected}`
    if (have < expected)
      return [`${head}. Fewer is good: run \`pnpm visual:text:update\` and commit the list.`]
    return [head, ...found.filter((f) => f.rule === rule).map((f) => `${where}: ${f.message}`)]
  })
}
