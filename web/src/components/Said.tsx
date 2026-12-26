import { spoken } from '@/features/help/spoken'

/** Text with "≈" or arrows: shown as it is, read out in words. Anything else is shown unchanged. */
export function Said({ children }: { children: React.ReactNode }) {
  if (typeof children !== 'string') return children
  const words = spoken(children)
  if (words === children) return children
  return (
    <>
      <span aria-hidden>{children}</span>
      <span className="sr-only">{words}</span>
    </>
  )
}
