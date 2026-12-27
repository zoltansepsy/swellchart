import { countText, FEW, shareText } from '@/lib/backtests'

/** A share with the number it rests on; below 30 it is marked "few". */
export function Rate({ share, n }: { share: number | null; n: number }) {
  return (
    <span className="inline-flex flex-col">
      <span>{shareText(share)}</span>
      <span className="text-xs text-muted-foreground">
        {countText(n, 'case')}
        {n < FEW && <span className="ml-1 text-warning">few</span>}
      </span>
    </span>
  )
}
