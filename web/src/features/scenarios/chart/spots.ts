/** The wave numbers and the names of the other counts, as labels for the layout. Pure. */
import type { Point, SpotLabel } from '@/features/chart/overlays/labels/types'
import type { LiveEnd, ScenarioDrawing } from '@/features/scenarios/chart/drawing'

const GAP = 6
/** How far left of a point its name goes to pass a wave number that stands on it. */
const PAST_PILL = 22
/** Places farther from a point, each with a leader to it: rows off it, and pixels left of it. */
const FURTHER = [
  [3, 0],
  [3, 60],
  [5, 0],
  [5, 60],
  [7, 60],
] as const

export interface Where {
  /** Pane coordinates; null off the pane, where nothing is named. */
  at: (time: number, price: number) => Point | null
  /** Where the wave in progress really ends, when that is beyond the stored end. */
  end: (countId: string) => LiveEnd | undefined
}

/** "Count 4"; "Counts 2, 4 also end here"; "Counts 2 to 5 also end here". */
function ranksText(ranks: readonly number[]) {
  const sorted = [...ranks].sort((a, b) => a - b)
  const run = sorted.length > 2 && sorted.at(-1)! - sorted[0]! === sorted.length - 1
  const list = run ? `${sorted[0]} to ${sorted.at(-1)}` : sorted.join(', ')
  return { text: `Counts ${list} also end here`, short: `Counts ${list}` }
}

/** The places a name that must be read tries after its usual ones, the nearest first. */
function around(to: Point, w: number, h: number): Point[] {
  const x = to.x - w / 2
  const y = to.y - h / 2
  const places: Point[] = [
    { x: to.x + GAP, y },
    { x: to.x - GAP - w, y },
  ]
  for (let row = 0; row <= 8; row++) {
    for (const column of [0, -0.5, 0.5, -1, 1, -2, 2]) {
      for (const side of row === 0 ? [0] : [-1, 1]) {
        places.push({ x: x + column * (w + GAP), y: y + side * (row * (h + 4) + GAP) })
      }
    }
  }
  const far = (p: Point) => Math.hypot(p.x - x, p.y - y)
  return places.sort((a, b) => far(a) - far(b))
}

/** `shown`: the highlighted count was asked for as a whole, so every wave of it must be named. */
export function countSpots(d: ScenarioDrawing, where: Where, shown = false): SpotLabel[] {
  const spots: SpotLabel[] = []
  const ranks = new Map<string, number>()
  for (const count of d.counts) {
    const point = (i: number) => {
      const stored = count.points[i]!
      const live = i === count.live ? where.end(count.id) : undefined
      const { time, price } = live ?? stored
      return where.at(time, price)
    }
    if (count.highlighted) {
      // The newest first: it wins where two have one place.
      for (let i = count.points.length - 1; i >= 0; i--) {
        const p = count.points[i]!
        spots.push({
          id: p.id,
          text: p.label,
          tone: count.tone,
          look: p.hollow ? 'hollow' : 'pill',
          rank: 10,
          must: shown,
          atNewest: true,
          places: (w, h) => {
            const to = point(i)
            if (!to) return []
            const x = to.x - w / 2
            const above = to.y - GAP - h
            const below = to.y + GAP
            const [near, other] = p.side === 'above' ? [above, below] : [below, above]
            const further = near + (p.side === 'above' ? -h - 3 : h + 3)
            return [
              { x, y: near },
              { x, y: further },
              { x, y: other },
              ...(shown ? around(to, w, h) : []),
            ]
          },
          leader: () => point(i),
        })
      }
      continue
    }
    const last = count.points.length - 1
    if (count.rank === null || last < 0) continue
    const id = `scn|${count.id}|line`
    ranks.set(id, count.rank)
    spots.push({
      id,
      text: `Count ${count.rank}`,
      tone: count.tone,
      look: 'outline',
      rank: 14 + count.rank / 100,
      mergeKey: 'count-end',
      atNewest: true,
      merge: (labels) => ranksText(labels.map((l) => ranks.get(l.id)!)),
      places: (w, h) => {
        const to = point(last)
        if (!to) return []
        return [
          { x: to.x + GAP, y: to.y - h / 2 },
          { x: to.x - GAP - w, y: to.y - h / 2 },
          { x: to.x - w / 2, y: to.y - GAP - h },
          { x: to.x - w / 2, y: to.y + GAP },
          // Past the wave number on the point, level with it or a row off.
          { x: to.x - PAST_PILL - w, y: to.y - h / 2 },
          { x: to.x - PAST_PILL - w, y: to.y - GAP - h - h / 2 },
          { x: to.x - PAST_PILL - w, y: to.y + h },
          // Candles and price labels crowd the newest end: rows further off, then further left.
          ...FURTHER.flatMap(([rows, left]) => [
            { x: to.x - w / 2 - left, y: to.y - h / 2 - rows * h },
            { x: to.x - w / 2 - left, y: to.y - h / 2 + rows * h },
          ]),
        ]
      },
      leader: () => point(last),
    })
  }
  return spots
}
