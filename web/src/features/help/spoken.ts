/** A figure as a screen reader should say it: "≈" is "about", arrows are "up" and "down". */
export const spoken = (text: string) =>
  text
    .replace(/≈\s*/g, 'about ')
    .replace(/↑\s*/g, 'up ')
    .replace(/↓\s*/g, 'down ')
    .replace(/\s+$/, '')
