import type { ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'

import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { SettingsChange } from '@/lib/settings'
import { FieldRow } from './FieldRow'
import { pageFields, type FormPage } from './fields'
import { SaveBar } from './SaveBar'
import { UnsavedChangesGuard } from './UnsavedChangesGuard'
import { useSettingsForm, type FormContext } from './useSettingsForm'

interface SettingsFormProps {
  pages: FormPage[]
  /** What the server has, and the code's defaults. */
  values: object
  defaults: object
  onSave: (change: SettingsChange) => Promise<unknown>
  /** What the guard names when leaving: "Risk and sizing". */
  label: string
  context?: FormContext
  /** Stories and tests: unsaved edits and server errors to start with. */
  initial?: Parameters<typeof useSettingsForm>[0]['initial']
  /** A notice above the first group. */
  before?: ReactNode
}

/** A settings form: its pages (tabs when more than one), explicit Save and Discard. */
export function SettingsForm({
  pages,
  values,
  defaults,
  onSave,
  label,
  context,
  initial,
  before,
}: SettingsFormProps) {
  const fields = pageFields(pages)
  const form = useSettingsForm({ fields, values, defaults, context, initial })

  const body = (page: FormPage) => (
    <div className="flex flex-col gap-4">
      {page.groups.map((group, i) => (
        <section
          key={group.title ?? i}
          aria-label={group.title}
          className="overflow-hidden rounded-lg border bg-card"
        >
          {group.title && (
            <h3 className="border-b px-4 py-2.5 text-sm font-medium">{group.title}</h3>
          )}
          <div className="divide-y">
            {group.fields.map((spec) => (
              <FieldRow key={spec.path} spec={spec} form={form} />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
  const pageHasErrors = (page: FormPage) =>
    pageFields([page]).some((f) => form.errors[f.path] !== undefined)

  return (
    <form
      noValidate
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault()
        void form.submit(onSave)
      }}
    >
      <UnsavedChangesGuard dirty={form.isDirty} section={label} />
      {form.formErrors.length > 0 && (
        <div
          role="alert"
          className="flex gap-2 rounded-lg border border-destructive/50 bg-destructive/10 p-3 text-sm"
        >
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
          <ul className="flex flex-col gap-1">
            {form.formErrors.map((message) => (
              <li key={message}>{message}</li>
            ))}
          </ul>
        </div>
      )}
      {before}
      {pages.length === 1 ? (
        body(pages[0]!)
      ) : (
        <Tabs defaultValue={pages[0]!.id}>
          <TabsList className="w-full overflow-x-auto">
            {pages.map((page) => (
              <TabsTrigger key={page.id} value={page.id}>
                {page.label}
                {pageHasErrors(page) && (
                  <span className="size-1.5 rounded-full bg-destructive">
                    <span className="sr-only">has errors</span>
                  </span>
                )}
              </TabsTrigger>
            ))}
          </TabsList>
          {pages.map((page) => (
            <TabsContent key={page.id} value={page.id} className="mt-2">
              {body(page)}
            </TabsContent>
          ))}
        </Tabs>
      )}
      <SaveBar
        count={form.count}
        saving={form.saving}
        saved={form.saved}
        onDiscard={form.discard}
      />
    </form>
  )
}
