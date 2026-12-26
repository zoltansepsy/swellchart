/** A figure as a screen reader should say it: "≈" is "about", arrows say which side of the price. */
export const spoken = (text: string) =>
  text
    .replace(/≈\s*/g, 'about ')
    .replace(/↑\s*/g, 'above ')
    .replace(/↓\s*/g, 'below ')
    .replace(/\s+$/, '')
