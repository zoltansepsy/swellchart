import { Bot } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'
import { useUi } from '@/stores/ui'

/** Chat drawer available on every screen (spec: AI copilot). */
export function CopilotDrawer() {
  const open = useUi((s) => s.copilotOpen)
  const setOpen = useUi((s) => s.setCopilotOpen)

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetContent side="right" className="w-full sm:max-w-md">
        <SheetHeader>
          <SheetTitle>Copilot</SheetTitle>
          <SheetDescription>Answers come only from the engine&apos;s own output.</SheetDescription>
        </SheetHeader>
        <EmptyState icon={Bot} title="Not connected yet">
          The copilot arrives with M8.
        </EmptyState>
      </SheetContent>
    </Sheet>
  )
}
