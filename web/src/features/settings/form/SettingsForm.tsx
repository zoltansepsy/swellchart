import { useEffect, useState, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'

import { useIsPhone } from '@/app/layout'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { SettingsChange } from '@/lib/settings'
import { FieldRow } from './FieldRow'
import { fieldId, pageFields, type FormPage } from './fields'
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
  const phone = useIsPhone()
  const form = useSettingsForm({ fields, values, defaults, context, initial })
  const [tab, setTab] = useState(pages[0]!.id)
  const { focusPath, clearFocus } = form

  // A refused save: show the tab of the first field to fix (adjusting state while rendering), then
  // focus the field once it is rendered: an inactive tab is unmounted.
  const focusPage = focusPath
    ? pages.find((p) => pageFields([p]).some((f) => f.path === focusPath))
    : undefined
  if (focusPage && focusPage.id !== tab) setTab(focusPage.id)
  useEffect(() => {
    if (!focusPath) return
    // The tab's content mounts a frame after the tab changes: try for a few frames.
    let frame = 0
    let tries = 0
    const focus = () => {
      const element = document.getElementById(fieldId(focusPath))
      if (element) {
        // A group of inputs (a record field) is not focusable itself: take its first control.
        const target = element.matches('input, button, select, textarea, [tabindex]')
          ? element
          : element.querySelector<HTMLElement>('input, button, [tabindex]:not([tabindex="-1"])')
        target?.focus()
        clearFocus()
      } else if (tries++ < 10) {
        frame = requestAnimationFrame(focus)
      } else {
        clearFocus()
      }
    }
    focus()
    return () => cancelAnimationFrame(frame)
  }, [focusPath, tab, clearFocus])

  const body = (page: FormPage) => (
    <div className="flex flex-col gap-4">
      {page.groups.map((group, i) => (
        <section
          key={group.title ?? i}
          aria-label={group.title}
          className="overflow-hidden rounded-lg border bg-card"
        >
          {group.title && (
            <div className="border-b px-4 py-2.5">
              <h3 className="text-sm font-medium">{group.title}</h3>
              {group.description && (
                <p className="text-xs text-muted-foreground">{group.description}</p>
              )}
            </div>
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
  const errorCount = (page: FormPage) =>
    pageFields([page]).filter((f) => form.errors[f.path] !== undefined).length
  const pageHasErrors = (page: FormPage) => errorCount(page) > 0
  const counts = pages
    .map((page) => ({ label: page.label, n: errorCount(page) }))
    .filter((c) => c.n > 0)
  const total = counts.reduce((sum, c) => sum + c.n, 0)
  const fieldCount = (n: number) => `${n} ${n === 1 ? 'field' : 'fields'}`
  const summary =
    pages.length === 1
      ? `Fix ${fieldCount(total)}`
      : counts.length === 1
        ? `Fix ${fieldCount(total)} on ${counts[0]!.label}`
        : `Fix ${fieldCount(total)}: ${counts.map((c) => `${c.n} on ${c.label}`).join(', ')}`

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
      {form.attempted && total > 0 && (
        <p role="alert" className="text-sm font-medium text-destructive">
          {summary}
        </p>
      )}
      {before}
      {pages.length === 1 ? (
        body(pages[0]!)
      ) : (
        // A phone has no room for a row of tabs: there the sections are a list.
        <Tabs
          value={tab}
          onValueChange={setTab}
          orientation={phone ? 'vertical' : 'horizontal'}
          className={phone ? 'flex-col' : undefined}
        >
          <TabsList aria-label="Parts of these settings" className="w-full">
            {pages.map((page) => (
              <TabsTrigger key={page.id} value={page.id} className={phone ? 'min-h-10' : undefined}>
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
