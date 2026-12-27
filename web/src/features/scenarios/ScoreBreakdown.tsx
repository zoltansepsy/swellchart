import { Hint } from '@/components/Hint'
import { breakdownRows, type BreakdownRow } from '@/features/scenarios/breakdown'

const signed = (n: number) => (n < 0 ? `−${Math.abs(n).toFixed(2)}` : n.toFixed(2))

/** The part's plain name; its hint keeps the method's own term. */
function Name({ row }: { row: BreakdownRow }) {
  if (!row.technical) return row.label
  return (
    <Hint term="score" name={row.label} live={`Technical name: ${row.technical}`}>
      {row.label}
    </Hint>
  )
}

/** How the score is made: each guideline from 0 to 1, then what was taken off. */
export function ScoreBreakdown({
  score,
  breakdown,
}: {
  score: number
  breakdown: Record<string, number>
}) {
  const { guidelines, penalties } = breakdownRows(breakdown)
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm">
        Score <span className="price">{score.toFixed(2)}</span> of 1
      </p>
      {guidelines.length + penalties.length > 0 && (
        <table className="w-full text-sm">
          <caption className="sr-only">Why this score</caption>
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
                  <Name row={r} />
                </th>
                <td className="py-0.5">
                  <span className="flex items-center justify-end gap-2">
                    <span
                      aria-hidden
                      className="block h-1 w-12 overflow-hidden rounded-full bg-muted"
                    >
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
            {penalties.map((r) => (
              <tr key={r.key}>
                <th scope="row" className="py-0.5 pr-2 text-left font-normal text-muted-foreground">
                  <Name row={r} />
                </th>
                <td className="price py-0.5 text-right text-invalidation">{signed(r.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
