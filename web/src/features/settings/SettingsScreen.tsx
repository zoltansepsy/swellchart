import { ChevronLeft, ChevronRight, Wallet } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, type ReactNode } from 'react'
import { Link, Navigate, useParams } from 'react-router'

import { useLayout } from '@/app/layout'
import { useAccountConnected } from '@/features/account/queries'
import { useMe } from '@/features/auth/me'
import type { RiskSettings } from '@/lib/settings'
import { cn } from '@/lib/utils'
import { AccountSection } from './AccountSection'
import { DisplayDevice } from './DisplayDevice'
import { EquityPanel } from './EquityPanel'
import { FollowNone } from './FollowNone'
import { FollowedInstrumentsSection } from './FollowedInstrumentsSection'
import { Notice } from './Notice'
import { PersonalSettingsSection } from './PersonalSettingsSection'
import { ALERTS_PAGE, DISPLAY_PAGE, FEES_PAGE, FILTERS_PAGE, RISK_PAGE } from './personalFields'
import { findSection, visibleSections, type Section, type SectionId } from './sections'
import { SettingsSkeleton } from './SettingsSkeleton'
import { TelegramSection } from './TelegramSection'

// The admin sections load only for admins.
const AnalysisSection = lazy(() =>
  import('./AnalysisSection').then((m) => ({ default: m.AnalysisSection })),
)
const WatchedInstrumentsSection = lazy(() =>
  import('./WatchedInstrumentsSection').then((m) => ({ default: m.WatchedInstrumentsSection })),
)
const MembersSection = lazy(() =>
  import('./MembersSection').then((m) => ({ default: m.MembersSection })),
)
const BybitSection = lazy(() => import('./BybitSection').then((m) => ({ default: m.BybitSection })))

function SectionBody({ id }: { id: SectionId }) {
  switch (id) {
    case 'account':
      return <AccountSection />
    case 'risk':
      return (
        <PersonalSettingsSection
          page={RISK_PAGE}
          before={(values) => {
            const { risk } = values as { risk: RiskSettings }
            return (
              <>
                <EquityPanel riskPerTrade={risk.risk_per_trade} />
                {/* With the Bybit source the own figure is not what is missing. */}
                {risk.equity_source === 'manual' && risk.account_equity_usd === null && (
                  <Notice>Set your account equity: plans are sized against it.</Notice>
                )}
              </>
            )
          }}
        />
      )
    case 'filters':
      return <PersonalSettingsSection page={FILTERS_PAGE} />
    case 'fees':
      return <PersonalSettingsSection page={FEES_PAGE} />
    case 'alerts':
      return (
        <PersonalSettingsSection
          page={ALERTS_PAGE}
          before={() => (
            <>
              <FollowNone />
              <Notice>
                Alerts are sent by Telegram once your chat is{' '}
                <Link to="/settings/telegram" className="underline underline-offset-3">
                  linked
                </Link>
                .
              </Notice>
            </>
          )}
        />
      )
    case 'display':
      return <PersonalSettingsSection page={DISPLAY_PAGE} after={<DisplayDevice />} />
    case 'instruments':
      return <FollowedInstrumentsSection />
    case 'telegram':
      return <TelegramSection />
    case 'bybit':
      return <BybitSection />
    case 'analysis':
      return <AnalysisSection />
    case 'watched':
      return <WatchedInstrumentsSection />
    case 'members':
      return <MembersSection />
  }
}

/** The section's header, focused when the section changes so a screen reader starts there. */
function SectionHeader({ section, level }: { section: Section; level: 'h1' | 'h2' }) {
  const ref = useRef<HTMLHeadingElement>(null)
  const first = useRef(true)
  useEffect(() => {
    if (first.current) first.current = false
    else ref.current?.focus()
  }, [section.id])
  const Heading = level
  return (
    <header className="flex flex-col gap-0.5">
      <Heading ref={ref} tabIndex={-1} className="text-lg font-semibold outline-none">
        {section.label}
      </Heading>
      <p className="text-sm text-muted-foreground">{section.description}</p>
    </header>
  )
}

function SectionPane({ section, level }: { section: Section; level: 'h1' | 'h2' }) {
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <SectionHeader section={section} level={level} />
      <Suspense fallback={<SettingsSkeleton />}>
        <SectionBody id={section.id} />
      </Suspense>
    </div>
  )
}

function GroupHeading({ children }: { children: ReactNode }) {
  return <h2 className="px-2 pt-3 pb-1 text-xs text-muted-foreground">{children}</h2>
}

function SectionNav({
  sections,
  current,
  wide,
}: {
  sections: Section[]
  current: SectionId
  wide: boolean
}) {
  const groups = [
    { title: 'Your settings', items: sections.filter((s) => s.group === 'personal') },
    { title: 'Admin only', items: sections.filter((s) => s.group === 'admin') },
  ].filter((g) => g.items.length > 0)
  return (
    <nav
      aria-label="Settings sections"
      className={cn('sticky top-6 flex shrink-0 flex-col self-start', wide ? 'w-56' : 'w-48')}
    >
      <h1 className="px-2 pb-1 text-lg font-semibold">Settings</h1>
      {groups.map((group) => (
        <div key={group.title} className="flex flex-col gap-0.5">
          <GroupHeading>{group.title}</GroupHeading>
          {group.items.map((s) => (
            <Link
              key={s.id}
              to={`/settings/${s.id}`}
              aria-current={s.id === current ? 'page' : undefined}
              className={cn(
                'flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-muted',
                s.id === current && 'bg-muted font-medium',
              )}
            >
              <s.icon className="size-4 text-muted-foreground" aria-hidden />
              {s.label}
            </Link>
          ))}
        </div>
      ))}
    </nav>
  )
}

function PhoneList({ sections, who }: { sections: Section[]; who: string | null }) {
  const groups = [
    { title: 'Your settings', items: sections.filter((s) => s.group === 'personal') },
    { title: 'Admin only', items: sections.filter((s) => s.group === 'admin') },
  ].filter((g) => g.items.length > 0)
  const connected = useAccountConnected()
  return (
    <div className="flex flex-col gap-4 p-4">
      <header className="flex flex-col gap-0.5">
        <h1 className="text-xl font-semibold">Settings</h1>
        {who && <p className="text-sm text-muted-foreground">Signed in as {who}</p>}
      </header>
      {connected && (
        // The way to the account screen on a phone: the tab bar keeps its places.
        <Link
          to="/account"
          className="flex min-h-14 items-center gap-3 rounded-lg border bg-card px-3 py-2"
        >
          <Wallet className="size-5 shrink-0 text-muted-foreground" aria-hidden />
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="text-sm font-medium">Bybit account</span>
            <span className="text-xs text-muted-foreground">Your equity, positions and fills</span>
          </span>
          <ChevronRight className="size-4 text-muted-foreground" aria-hidden />
        </Link>
      )}
      {groups.map((group) => (
        <section key={group.title} aria-label={group.title} className="flex flex-col gap-1.5">
          <h2 className="px-1 text-xs text-muted-foreground">{group.title}</h2>
          <ul className="divide-y overflow-hidden rounded-lg border bg-card">
            {group.items.map((s) => (
              <li key={s.id}>
                <Link
                  to={`/settings/${s.id}`}
                  className="flex min-h-14 items-center gap-3 px-3 py-2"
                >
                  <s.icon className="size-5 shrink-0 text-muted-foreground" aria-hidden />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="text-sm font-medium">{s.label}</span>
                    <span className="text-xs text-muted-foreground">{s.description}</span>
                  </span>
                  <ChevronRight className="size-4 text-muted-foreground" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

export function SettingsScreen() {
  const { section: id } = useParams()
  const me = useMe()
  const { mode } = useLayout()
  const role = me.data?.role
  const sections = visibleSections(role)
  const section = findSection(id, role)

  // An unknown section, or an admin one for a trader, goes back to the list. Wait for /me first:
  // the role decides what exists.
  if (id !== undefined && me.data && section === null) return <Navigate to="/settings" replace />

  const phone = mode === 'phone'
  if (phone && !section)
    return (
      <PhoneList
        sections={sections}
        who={
          me.data
            ? `${me.data.display_name ?? me.data.email} · ${role === 'admin' ? 'Admin' : 'Trader'}`
            : null
        }
      />
    )

  const shown = section ?? sections[0]!
  // One tree for every width: only the way around the section differs, so a window that crosses
  // 768 px keeps the section mounted, with what was typed in it.
  return (
    <div className={phone ? 'flex flex-col gap-4 p-4' : 'mx-auto flex max-w-5xl gap-8 p-6'}>
      {phone ? (
        <Link
          to="/settings"
          className="flex min-h-10 items-center gap-1 self-start text-sm text-muted-foreground"
        >
          <ChevronLeft className="size-4" aria-hidden /> Settings
        </Link>
      ) : (
        <SectionNav sections={sections} current={shown.id} wide={mode === 'desktop'} />
      )}
      <div className={phone ? 'min-w-0' : 'max-w-2xl min-w-0 flex-1'}>
        <SectionPane section={shown} level={phone ? 'h1' : 'h2'} />
      </div>
    </div>
  )
}
