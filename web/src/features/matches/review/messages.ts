/** The dialog's sentences. Pure. */
import { sizeText, stampText } from '@/features/account/text'
import { errorMessage } from '@/features/settings/messages'
import { isClosing, sideName, symbolOfMatch } from '@/features/matches/text'
import { ApiError } from '@/lib/api'
import type { Match, MatchChanged, MatchFill } from '@/lib/matches'
import { PLAN_STATUS_LABELS, type PlanStatus } from '@/lib/plans'
import { average, isStored, removesMatch, totalQty, type Choice, type Draft } from './draft'

export const NONE_LATER =
  'You can change this later on the Plans screen, under Trades without a plan.'

export function formTitle(match: Match): string {
  switch (match.state) {
    case 'none':
      return 'Choose a plan for this trade'
    case 'proposed':
      return 'Is this trade one of your plans?'
    case 'confirmed':
      return 'Change this match'
    case 'update':
      return isClosing(match) ? 'This trade is closed' : 'This trade has more fills'
  }
}

export function formDescription(match: Match): string {
  const symbol = symbolOfMatch(match)
  return `${sideName(match.side)} ${symbol} · ${sizeText(match.qty, symbol)} · opened ${stampText(match.opened_at)}`
}

/** How many of the chosen plan's linked fills are added to what the member opened. */
export function heldFills(match: Match, draft: Draft): MatchFill[] {
  if (!draft.held) return []
  const shown = new Set([...match.fills, ...match.exit_fills].map((f) => f.exec_id))
  return [...draft.entry, ...draft.exit].filter((f) => !shown.has(f.exec_id))
}

const fillCount = (n: number) => `${n} ${n === 1 ? 'fill' : 'fills'}`

/** What confirming the choice does. `status`: the chosen plan's, when it is known. */
export function effectText(
  match: Match,
  draft: Draft,
  choice: Choice,
  status: PlanStatus | undefined,
): string {
  if (choice === null) {
    const what = removesMatch(match, draft)
      ? `Plan #${match.plan_id} loses this match: the journal entry with these prices and its notes is deleted, and the plan goes back to how it was before, or is expired if its time is over.`
      : 'Swellchart stops asking about these fills. No journal changes.'
    return `${what} ${NONE_LATER}`
  }
  const plan = `Plan #${choice}`
  const parts: string[] = []
  if (draft.exitPrice !== null && status !== 'closed') {
    parts.push(`${plan} will be marked closed, with these prices in its journal.`)
  } else if (status === 'taken' || status === 'closed' || status === undefined) {
    parts.push(`${plan}’s journal will hold these prices.`)
  } else {
    parts.push(`${plan} will be marked taken, with these prices in its journal.`)
  }
  const held = heldFills(match, draft).length
  if (held > 0) {
    parts.push(
      `It already holds ${held} other ${held === 1 ? 'fill' : 'fills'} of this trade. ${held === 1 ? 'It stays' : 'They stay'} with it, and the prices below are the averages of all of them.`,
    )
  }
  if (isStored(match) && choice !== match.plan_id && removesMatch(match, draft)) {
    parts.push(`Plan #${match.plan_id} loses this match and goes back to how it was before.`)
  }
  return parts.join(' ')
}

export const linksText = (draft: Draft): string => {
  const n = draft.entry.length + draft.exit.length
  return `Confirming links exactly ${n === 1 ? 'this fill' : `these ${fillCount(n)}`} to the plan.`
}

/** After saving. `price`: a price as it is written. */
export function resultText(
  answer: MatchChanged,
  sent: { qty: number; fillPrice: number; exitPrice: number | null; symbol: string },
  price: (value: number) => string,
): string {
  const { plan, left } = answer
  const word = (status: PlanStatus) => PLAN_STATUS_LABELS[status].toLowerCase()
  const moved = left && left.id !== plan?.id ? left : null
  if (!plan) {
    const after = moved ? ` Plan #${moved.id} is ${word(moved.status)} again.` : ''
    return `These fills belong to none of your plans.${after}`
  }
  if (moved) {
    return `Plan #${plan.id} has the match now. Plan #${moved.id} is ${word(moved.status)} again.`
  }
  const exit = sent.exitPrice === null ? '' : `, exit ${price(sent.exitPrice)}`
  return `Plan #${plan.id} is now ${word(plan.status)}. Entry ${price(sent.fillPrice)}${exit} for ${sizeText(sent.qty, sent.symbol)}.`
}

export function arrivedText(
  fills: readonly MatchFill[],
  symbol: string,
  price: (value: number) => string,
): string {
  const size = sizeText(totalQty(fills), symbol)
  return fills.length === 1
    ? `1 more fill has arrived: ${size} at ${price(fills[0]!.price)}. It is not part of what you confirm.`
    : `${fills.length} more fills have arrived: ${size}, on average at ${price(average(fills))}. They are not part of what you confirm.`
}

export function leftOutArrivedText(
  fills: readonly MatchFill[],
  symbol: string,
  price: (value: number) => string,
): string {
  const size = sizeText(totalQty(fills), symbol)
  return `You left out ${fillCount(fills.length)}: ${size} at ${price(average(fills))}. ${fills.length === 1 ? 'It is' : 'They are'} not part of this match.`
}

export const closedByHandText = (plan: number): string =>
  `Plan #${plan} is already closed in its journal, by hand, so it takes no fills. Choose another plan or “None of my plans”.`

export interface Failure {
  text: string
  /** What the member can do: read the list again, only close, or try again from the form. */
  next: 'refresh' | 'close' | 'stay'
}

export function failureOf(error: Error): Failure {
  const status = error instanceof ApiError ? error.status : null
  if (status === 409) return { text: errorMessage(error), next: 'refresh' }
  if (status === 404 && (error as ApiError).detail === 'Fill not found') {
    return {
      text: 'These fills are no longer stored. The Bybit account may have been disconnected. You can still record the trade in the plan’s journal by hand.',
      next: 'close',
    }
  }
  if (status === 404 && (error as ApiError).detail === 'Plan not found') {
    return { text: 'This plan no longer exists. Choose another one.', next: 'stay' }
  }
  if (status === null || status >= 500) {
    return {
      text: 'No clear answer came from the server, so this may have been saved. Sending it again is safe: the same match is stored once.',
      next: 'stay',
    }
  }
  return { text: errorMessage(error), next: 'stay' }
}
