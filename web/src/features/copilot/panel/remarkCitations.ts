import { parseCitation } from '@/features/copilot/panel/citations'
import type { CopilotRef } from '@/lib/copilot'

/*
 * Answers are full of figures, and markdown reads some of them as formatting: "> 96,000" as a
 * quote, "6,000*1.618*2" as italics, "+ 5%" as a bullet. Those marks, and square brackets (links,
 * images, footnotes and definitions would swallow text), are swapped for rare punctuation before
 * parsing. This plugin puts them back, turns the citations into `cite` elements, and mends what
 * parsing would still drop: extra table cells, list numbers and a code fence's first line.
 */
const OPEN = '⸢'
const CLOSE = '⸣'
const BRACKETED = /⸢([^⸢⸣\n]{1,500})⸣/g
/** Each mask is one character for one, so positions in the masked text are the source's. */
const MARKS: Record<string, string> = {
  [OPEN]: '[',
  [CLOSE]: ']',
  '⸤': '>',
  '⸥': '*',
  '⸦': '+',
  '⸧': '.',
  '⸨': ')',
}

/** A marker that opens a quote or a list item, with the space before it. */
const MARKER = /^[ \t]*(?:>|[-*+](?=[ \t])|\d{1,9}[.)](?=[ \t]))/
/** A list number too long for the room left of the text. */
const LONG_NUMBER = /^([ \t]*)(\d{3,})([.)])(?=[ \t]|$)/

/**
 * The quote marks and "+" bullets at the start of a line that has a figure after them are signs
 * ("> 96,000", "+ 5%"), so they stay text, and so does a list number of three digits or more.
 */
function maskMarkers(line: string): string {
  let done = ''
  let rest = line
  for (;;) {
    const long = LONG_NUMBER.exec(rest)
    if (long) {
      const dot = long[3] === '.' ? '⸧' : '⸨'
      return done + long[1] + long[2] + dot + rest.slice(long[0].length)
    }
    const found = MARKER.exec(rest)
    if (!found) return done + rest
    let marker = found[0]
    rest = rest.slice(marker.length)
    if (/\d/.test(rest)) marker = marker.replace(/>$/, '⸤').replace(/\+$/, '⸦')
    done += marker
  }
}

/** A character that "*" can multiply: part of a word or a figure. */
const OPERAND_BEFORE = /[\p{L}\p{N}%)]/u
const OPERAND_AFTER = /[\p{L}\p{N}($€£+\-−.]/u
const FIGURE = /[\p{N}%]/u

/**
 * "*" between two operands, one of them a figure, multiplies: "6,000*1.618", "①*1.618*wave". Before
 * a digit it always does, also inside italics; elsewhere it is left alone where it closes emphasis
 * opened earlier on the line: "**62%**(relative)".
 */
function maskTimes(line: string): string {
  const open = new Set<number>()
  return line.replace(/\*+/g, (stars: string, at: number) => {
    const before = line[at - 1] ?? ' '
    const after = line[at + stars.length] ?? ' '
    const times =
      OPERAND_BEFORE.test(before) &&
      OPERAND_AFTER.test(after) &&
      (FIGURE.test(before) || FIGURE.test(after))
    if (times && /\d/.test(after)) return '⸥'.repeat(stars.length)
    if (open.has(stars.length) && !/\s/.test(before)) {
      open.delete(stars.length)
      return stars
    }
    if (times) return '⸥'.repeat(stars.length)
    if (!/\s/.test(after)) open.add(stars.length)
    return stars
  })
}

export const maskMarkdown = (markdown: string) =>
  markdown
    .replaceAll('[', OPEN)
    .replaceAll(']', CLOSE)
    .split('\n')
    .map((line) => maskTimes(maskMarkers(line)))
    .join('\n')

const unmask = (text: string) => text.replace(/[⸢⸣⸤⸥⸦⸧⸨]/g, (mark) => MARKS[mark]!)

interface Node {
  type: string
  value?: string
  alt?: string
  lang?: string | null
  meta?: string | null
  ordered?: boolean
  align?: unknown[]
  position?: { start: { offset?: number } }
  children?: Node[]
  data?: { hName?: string; hProperties: Record<string, string | number> }
}

const text = (value: string): Node => ({ type: 'text', value: unmask(value) })
const cite = ({ kind, id }: CopilotRef): Node => ({
  type: 'citation',
  data: { hName: 'cite', hProperties: { dataKind: kind, dataId: id } },
  children: [],
})

/** The nodes for one bracket's content, or null when it is not a citation. */
function citationNodes(inner: string): Node[] | null {
  const parts = parseCitation(inner)
  if (!parts) return null
  // Only ids: one chip each. With other words between them, the bracket and commas stay.
  if (parts.every((p) => 'ref' in p)) {
    return parts.flatMap((p, i) => ('ref' in p ? [...(i ? [text(' ')] : []), cite(p.ref)] : []))
  }
  const inside = parts.flatMap((p, i) => {
    const comma = i ? ',' : ''
    if (!('ref' in p)) return [text(comma + p.text)]
    const before = comma + /^\s*/.exec(p.written)![0]
    return [text(before), cite(p.ref), text(/\s*$/.exec(p.written)![0])]
  })
  return [text('['), ...inside, text(']')].filter((n) => n.type !== 'text' || n.value !== '')
}

function splitText(value: string): Node[] {
  const out: Node[] = []
  let done = 0
  for (const match of value.matchAll(BRACKETED)) {
    const nodes = citationNodes(match[1]!)
    if (!nodes) continue
    out.push(text(value.slice(done, match.index)), ...nodes)
    done = match.index + match[0].length
  }
  out.push(text(value.slice(done)))
  return out.filter((n) => n.type !== 'text' || n.value !== '')
}

/** Inline code that is one citation and nothing else. */
function codeCitation(value: string): Node[] | null {
  const inner = /^⸢([^⸢⸣]+)⸣$/.exec(value)?.[1]
  const nodes = inner === undefined ? null : citationNodes(inner)
  return nodes && nodes.every((n) => n.type === 'citation' || n.value === ' ') ? nodes : null
}

/** HTML drops a row's cells beyond the header's: the table is widened to its longest row. */
function widen(table: Node) {
  const [header, ...rows] = table.children!
  const width = Math.max(...[header!, ...rows].map((row) => row.children!.length))
  while (header!.children!.length < width)
    header!.children!.push({ type: 'tableCell', children: [] })
  table.align = Array.from({ length: width }, (_, i) => table.align?.[i] ?? null)
}

/** "1, 3, 7" must not show as "1, 2, 3": every item carries the number it was written with. */
function numberItems(list: Node, source: string) {
  for (const item of list.children!) {
    const at = item.position?.start.offset
    const written = at === undefined ? null : /^\d+/.exec(source.slice(at, at + 10))
    if (written) item.data = { hProperties: { value: Number(written[0]) } }
  }
}

function walk(node: Node, source: string): void {
  if (node.alt !== undefined) node.alt = unmask(node.alt)
  if (node.type === 'table') widen(node)
  if (node.type === 'list' && node.ordered) numberItems(node, source)
  if (node.type === 'code' && node.lang) {
    // What follows the opening fence is part of what was written.
    node.value = `${[node.lang, node.meta].filter(Boolean).join(' ')}\n${node.value}`
    node.lang = node.meta = null
  }
  if (!node.children) {
    if (node.value !== undefined) node.value = unmask(node.value)
    return
  }
  node.children = node.children.flatMap((child) => {
    if (child.type === 'text') return splitText(child.value ?? '')
    if (child.type === 'inlineCode') {
      const found = codeCitation(child.value ?? '')
      if (found) return found
    }
    walk(child, source)
    return [child]
  })
}

export function remarkCitations() {
  return (tree: unknown, file: { value: unknown }) => walk(tree as Node, String(file.value))
}
