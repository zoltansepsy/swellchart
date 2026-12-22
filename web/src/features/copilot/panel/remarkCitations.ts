import { parseCitation } from '@/features/copilot/panel/citations'
import type { CopilotRef } from '@/lib/copilot'

/*
 * Square brackets are swapped for two rare punctuation marks before the markdown is parsed, so none
 * of them is read as a link, an image, a footnote or a definition that would swallow text. This
 * plugin puts them back, and turns the citations into `cite` elements.
 */
const OPEN = '⸢'
const CLOSE = '⸣'
const BRACKETED = /⸢([^⸢⸣\n]{1,500})⸣/g

export const maskBrackets = (markdown: string) =>
  markdown.replaceAll('[', OPEN).replaceAll(']', CLOSE)

const unmask = (text: string) => text.replaceAll(OPEN, '[').replaceAll(CLOSE, ']')

interface Node {
  type: string
  value?: string
  alt?: string
  children?: Node[]
  data?: { hName: string; hProperties: { dataKind: string; dataId: string } }
}

const text = (value: string): Node => ({ type: 'text', value })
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
    return 'ref' in p ? [...(i ? [text(', ')] : []), cite(p.ref)] : [text(comma + p.text)]
  })
  return [text('['), ...inside, text(']')]
}

function splitText(value: string): Node[] {
  const out: Node[] = []
  let done = 0
  for (const match of value.matchAll(BRACKETED)) {
    const nodes = citationNodes(match[1]!)
    if (!nodes) continue
    out.push(text(unmask(value.slice(done, match.index))), ...nodes)
    done = match.index + match[0].length
  }
  out.push(text(unmask(value.slice(done))))
  return out.filter((n) => n.type !== 'text' || n.value !== '')
}

/** Inline code that is one citation and nothing else. */
function codeCitation(value: string): Node[] | null {
  const inner = /^⸢([^⸢⸣]+)⸣$/.exec(value)?.[1]
  const nodes = inner === undefined ? null : citationNodes(inner)
  return nodes && nodes.every((n) => n.type === 'citation' || n.value === ' ') ? nodes : null
}

function walk(node: Node): void {
  if (node.alt !== undefined) node.alt = unmask(node.alt)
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
    walk(child)
    return [child]
  })
}

export function remarkCitations() {
  return (tree: unknown) => walk(tree as Node)
}
