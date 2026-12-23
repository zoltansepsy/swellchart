import { useCommandState } from 'cmdk'
import { Bot } from 'lucide-react'

import { CommandItem } from '@/components/ui/command'
import { ASK_VALUE, questionFrom } from '@/features/copilot/ask'

export function AskItem({ onAsk }: { onAsk: (question: string | null) => void }) {
  const question = useCommandState((s) => questionFrom(s.search))
  return (
    <CommandItem value={ASK_VALUE} onSelect={() => onAsk(question)}>
      <Bot aria-hidden />
      <span className="truncate">
        {question === null ? ASK_VALUE : `${ASK_VALUE}: "${question}"`}
      </span>
    </CommandItem>
  )
}
