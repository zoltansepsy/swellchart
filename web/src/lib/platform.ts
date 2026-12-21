/** The modifier key's label for shortcut hints: ⌘ on Apple platforms, else Ctrl. */
export function modKeyLabel(nav: Pick<Navigator, 'platform'> = navigator): string {
  return /Mac|iPhone|iPad|iPod/i.test(nav.platform) ? '⌘' : 'Ctrl'
}
