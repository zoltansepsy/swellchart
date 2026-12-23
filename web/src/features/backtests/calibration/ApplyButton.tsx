import { useId } from 'react'

import { Button } from '@/components/ui/button'

/** An apply button, with why it is off beside it. */
export function ApplyButton({
  label,
  blocked,
  loading,
  onClick,
}: {
  label: string
  blocked: string | null
  loading: boolean
  onClick: () => void
}) {
  const id = useId()
  return (
    <div className="flex flex-col items-start gap-1">
      <Button
        disabled={!!blocked || loading}
        aria-describedby={blocked ? id : undefined}
        onClick={onClick}
      >
        {label}
      </Button>
      {blocked && (
        <p id={id} className="text-sm text-muted-foreground">
          {blocked}
        </p>
      )}
    </div>
  )
}
