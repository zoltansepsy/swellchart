import { Skeleton } from '@/components/ui/skeleton'

export function SettingsSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading settings"
      aria-busy="true"
      className="flex flex-col gap-4 rounded-lg border bg-card p-4"
    >
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-10 w-full md:h-8 md:w-60" />
        </div>
      ))}
    </div>
  )
}
