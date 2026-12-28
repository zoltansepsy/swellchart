import { dayHeading } from '@/features/news/text'
import type { PriceMove } from '@/lib/moves'

/** The moves by the day they were found, in the member's time zone; the order is the server's. */
export function movesByDay(moves: PriceMove[], now: Date): { day: string; moves: PriceMove[] }[] {
  const days: { day: string; moves: PriceMove[] }[] = []
  for (const move of moves) {
    const day = dayHeading(move.ended_at, now)
    const last = days.at(-1)
    if (last?.day === day) last.moves.push(move)
    else days.push({ day, moves: [move] })
  }
  return days
}

/** Today's moves for the tab: null when there is none, "50+" when more than were loaded. */
export function todayCount(moves: PriceMove[], now: Date, more: boolean): string | null {
  const today = moves.filter((m) => dayHeading(m.ended_at, now) === 'Today').length
  if (today === 0) return null
  return more && today === moves.length ? `${today}+` : String(today)
}
