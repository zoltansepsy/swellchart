/** Which posts of the list are folded into one line. */
import { timeNear } from '@/features/news/text'
import type { Headline } from '@/lib/news'

export type Entry =
  | { type: 'row'; headline: Headline }
  /** `posts`: newest first. `more`: the run may go on beyond what is loaded. */
  | { type: 'fold'; posts: Headline[]; more: boolean }

/** Never folded: an official body's post, and one on the topic where a missed line can cost money. */
const foldable = (h: Headline) => h.kind === 'post' && !h.official && h.topic !== 'hack_outage'

/**
 * Of three or more posts in a row the newest stands and the rest are one fold.
 * `goesOn`: the first headline not loaded is a post.
 */
export function folded(headlines: Headline[], { goesOn = false } = {}): Entry[] {
  const entries: Entry[] = []
  let run: Headline[] = []
  const end = (more: boolean) => {
    const [head, ...rest] = run
    run = []
    if (!head) return
    entries.push({ type: 'row', headline: head })
    if (rest.length >= 2) entries.push({ type: 'fold', posts: rest, more })
    else for (const headline of rest) entries.push({ type: 'row', headline })
  }
  for (const headline of headlines) {
    if (foldable(headline)) run.push(headline)
    else {
      end(false)
      entries.push({ type: 'row', headline })
    }
  }
  end(goesOn)
  return entries
}

const NAMED = 3

/** "4 more posts, 14:31–14:51 · @a, @b". */
export function foldWords(posts: Headline[], more: boolean): string {
  const [newest, oldest] = [posts[0]!, posts.at(-1)!]
  const at = (h: Headline) => timeNear(h.listed_at, newest.listed_at)
  const handles = [...new Set(posts.flatMap((p) => (p.handle ? [`@${p.handle}`] : [])))]
  const others = handles.length - NAMED
  const who = handles.slice(0, NAMED).join(', ') + (others > 0 ? ` and ${others} more` : '')
  const times = at(oldest) === at(newest) ? at(newest) : `${at(oldest)}–${at(newest)}`
  return `${more ? 'At least ' : ''}${posts.length} more posts, ${times}${who && ` · ${who}`}`
}
