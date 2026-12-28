import { Hint } from '@/components/Hint'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { FILTER_SOURCES, POSTS_LABELS, TOPIC_LABELS } from '@/features/news/text'
import type { NewsFilter, NewsPosts, NewsTopic } from '@/lib/news'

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
      <SelectTrigger size="sm" aria-label={label} className="pointer-coarse:data-[size=sm]:h-10">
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
      <Filter<NonNullable<NewsFilter['source']>>
        label="Source"
        all="All sources"
        names={FILTER_SOURCES}
        value={filter.source}
        onChange={(source) => onChange({ ...filter, source })}
      />
      <div className="flex items-center gap-2 max-sm:w-full">
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          spacing={0}
          aria-label="Posts"
          value={filter.posts ?? 'all'}
          // The pressed one again would leave none: it stays.
          onValueChange={(posts) => posts && onChange({ ...filter, posts: posts as NewsPosts })}
          className="max-sm:flex-1"
        >
          {Object.entries(POSTS_LABELS).map(([key, name]) => (
            <ToggleGroupItem key={key} value={key} className="max-sm:flex-1 pointer-coarse:h-10">
              {name}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <Hint term="post" bare />
      </div>
    </div>
  )
}
