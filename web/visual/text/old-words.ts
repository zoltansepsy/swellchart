/**
 * The old names that no screen shows any more (README, "Texts that touch"): "Scenario" (say "Wave
 * count"), "Inv" ("Invalid below" or "above") and "T1" to "T3" ("Target 1").
 */
const OLD = /\bscenarios?\b|\bInv\b|\bT[123]\b/i

/**
 * Stories that still show one: the start of their id and the word. Each entry belongs to a part of
 * the interface that is renamed in a change of its own, which removes it. Add none.
 */
export const OLD_WORDS_LEFT: readonly { story: string; word: RegExp }[] = [
  // The chart's canvas and old legend (labels on the chart; the legend leaves the chart).
  { story: 'chart-', word: /\b(Inv|T[123])\b/ },
  // Plans: their cards, table, ruler and drawer, also inside the shell.
  { story: 'plans-', word: /\bT[123]\b/ },
  { story: 'shell-', word: /\bT[123]\b/ },
  // Road maps (one of the other screens).
  { story: 'road-maps-', word: /\bscenario\b/i },
  // The colour tokens' own names, as in the code.
  { story: 'design-tokens--', word: /^scenario-[1-5]$/ },
]

/** `text` without every match of `word`. */
const without = (text: string, word: RegExp) =>
  text.replace(new RegExp(word.source, `${word.flags}g`), '')

/** The texts of a story that use an old name; its entries excuse their own word, no more. */
export function oldWords(story: string, texts: readonly { text: string }[]): string[] {
  const excused = OLD_WORDS_LEFT.filter((e) => story.startsWith(e.story))
  return texts
    .map((t) => t.text)
    .filter((text) => OLD.test(excused.reduce((t, e) => without(t, e.word), text)))
}
