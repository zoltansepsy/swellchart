import { breakdownRows } from '@/features/scenarios/breakdown'

const signed = (n: number) => (n < 0 ? `−${Math.abs(n).toFixed(2)}` : n.toFixed(2))

/** How the score is made: each guideline from 0 to 1, then the penalties taken off. */
export function ScoreBreakdown({ breakdown }: { breakdown: Record<string, number> }) {
  const { guidelines, penalties } = breakdownRows(breakdown)
  if (guidelines.length + penalties.length === 0) return null
  return (
    <table className="w-full text-sm">
      <caption className="pb-1 text-left text-sm font-medium">Score breakdown</caption>
      <thead className="sr-only">
        <tr>
          <th scope="col">Guideline</th>
          <th scope="col">Score</th>
        </tr>
      </thead>
      <tbody>
        {guidelines.map((r) => (
          <tr key={r.key}>
            <th scope="row" className="py-0.5 pr-2 text-left font-normal text-muted-foreground">
              {r.label}
            </th>
            <td className="py-0.5">
              <span className="flex items-center justify-end gap-2">
                <span aria-hidden className="block h-1 w-12 overflow-hidden rounded-full bg-muted">
                  <span
                    className="block h-full rounded-full bg-primary"
                    style={{ width: `${Math.round(Math.min(1, Math.max(0, r.value)) * 100)}%` }}
                  />
                </span>
                <span className="price w-9 text-right">{signed(r.value)}</span>
              </span>
            </td>
          </tr>
        ))}
      </tbody>
      {penalties.length > 0 && (
        <tbody>
          <tr>
            <th colSpan={2} scope="colgroup" className="pt-2 pb-0.5 text-left text-sm font-medium">
              Penalties
            </th>
          </tr>
          {penalties.map((r) => (
            <tr key={r.key}>
              <th scope="row" className="py-0.5 pr-2 text-left font-normal text-muted-foreground">
                {r.label}
              </th>
              <td className="price py-0.5 text-right text-invalidation">{signed(r.value)}</td>
            </tr>
          ))}
        </tbody>
      )}
    </table>
  )
}
