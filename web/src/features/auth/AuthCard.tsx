import type { ReactNode } from 'react'

interface AuthCardProps {
  title: string
  description: ReactNode
  error?: string | null
  children?: ReactNode
}

/** The centred card that sign-in and the first-sign-in steps share. */
export function AuthCard({ title, description, error, children }: AuthCardProps) {
  return (
    <main className="flex min-h-dvh items-center justify-center bg-background p-4">
      <div className="w-full max-w-sm rounded-lg border bg-card p-6">
        <h1 className="mb-1 text-lg font-semibold">{title}</h1>
        <p className="mb-6 text-sm text-muted-foreground">{description}</p>
        {children}
        {error && (
          <p role="alert" className="mt-4 text-sm text-destructive">
            {error}
          </p>
        )}
      </div>
    </main>
  )
}
