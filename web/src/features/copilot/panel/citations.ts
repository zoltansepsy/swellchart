import type { CopilotRef, RefKind } from '@/lib/copilot'

export type CitationPart = { ref: CopilotRef; written: string } | { text: string }

/** The shape of each kind's ids. "mid-2025" is not a count, "102,600" not a gap. */
const ID: Record<RefKind, RegExp> = {
  scenario: /^[A-Za-z0-9@._-]{1,80}-\d+[mhdw]-\d+$/,
  gap: /^\d+$/,
  plan: /^\d+$/,
}
const NAMED = /^\s*(scenario|gap|plan)\s+(\S+)\s*$/i
/** Every comma but a thousands separator, which has digits on both sides and no space. */
const SEPARATOR = /(?<!\d),|,(?!\d)/

function named(segment: string): CopilotRef | null {
  const found = NAMED.exec(segment)
  if (!found) return null
  const kind = found[1]!.toLowerCase() as RefKind
  return ID[kind].test(found[2]!) ? { kind, id: found[2]! } : null
}

/**
 * What is between a pair of square brackets: "gap 4512", or a list such as "gap 4512, 4520" or
 * "scenario btc-1d-000002, and the matching 1w counts". Null when it does not start with a kind and
 * an id. Only a count's id is read without its word, and only in a list of nothing but ids: a bare
 * number is more likely a price than a gap or a plan. Parts that are not ids come back as written.
 * A missing chip is harmless, a wrong one is not.
 */
export function parseCitation(inner: string): CitationPart[] | null {
  const segments = inner.split(SEPARATOR)
  let kind: RefKind | null = null
  const refs = segments.map((segment) => {
    const full = named(segment)
    if (full) {
      kind = full.kind
      return { ref: full, bare: false }
    }
    const id = segment.trim()
    return kind === 'scenario' && ID[kind].test(id) ? { ref: { kind, id }, bare: true } : null
  })
  if (!refs[0]) return null
  const onlyIds = refs.every((r) => r !== null)
  return segments.map((segment, i) => {
    const found = refs[i]
    return found && (onlyIds || !found.bare)
      ? { ref: found.ref, written: segment }
      : { text: segment }
  })
}
