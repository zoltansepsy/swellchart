import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { SOURCE_NAMES, TOPIC_LABELS } from '@/features/news/text'
import type { NewsFilter, NewsSource, NewsTopic } from '@/lib/news'

const ALL = 'all'

function Filter<T extends string>({
  label,
  all,
  names,
  value,
  onChange,
}: {
  label: string
  all: string
  names: Record<T, string>
  value: T | null
  onChange: (value: T | null) => void
}) {
  return (
    <Select value={value ?? ALL} onValueChange={(v) => onChange(v === ALL ? null : (v as T))}>
      <SelectTrigger size="sm" aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={ALL}>{all}</SelectItem>
        {Object.entries<string>(names).map(([key, name]) => (
          <SelectItem key={key} value={key}>
            {name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function NewsFilters({
  filter,
  onChange,
}: {
  filter: NewsFilter
  onChange: (filter: NewsFilter) => void
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Filter<NewsTopic>
        label="Topic"
        all="All topics"
        names={TOPIC_LABELS}
        value={filter.topic}
        onChange={(topic) => onChange({ ...filter, topic })}
      />
      <Filter<NewsSource>
        label="Source"
        all="All sources"
        names={SOURCE_NAMES}
        value={filter.source}
        onChange={(source) => onChange({ ...filter, source })}
      />
    </div>
  )
}
