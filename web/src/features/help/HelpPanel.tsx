import { ArrowLeft, Bot, ChevronRight, Search } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation } from 'react-router'

import { useIsPhone } from '@/app/layout'
import { ErrorState } from '@/components/ErrorState'
import { Fold } from '@/components/Fold'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { EXAMPLES } from '@/features/help/examples'
import { closeHelp, showHelp, useHelp } from '@/features/help/helpStore'
import { appKeys, chartKeys, type KeyLine } from '@/features/help/keys'
import { loadTermTexts } from '@/features/help/loadTermTexts'
import {
  KEYS,
  NOT_SHOWN,
  onScreen,
  SCREEN_INFO,
  screenOf,
  searchTerms,
  showScreen,
  termName,
} from '@/features/help/search'
import type { TermGroup, TermText } from '@/features/help/termTexts'
import type { TermKey } from '@/features/help/terms'
import { reloadPage } from '@/lib/reload'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

type Texts = Record<TermKey, TermText>

const ROW =
  'flex w-full items-center gap-2 rounded-md py-2 text-left text-sm outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50'

/** Terms as a list: the name, and the hint under it where there is room for it. */
function Words({ keys, texts, hints }: { keys: TermKey[]; texts: Texts; hints?: boolean }) {
  return (
    <ul>
      {keys.map((key) => (
        <li key={key} className="border-t first:border-t-0">
          <button type="button" className={`${ROW} min-h-11`} onClick={() => showHelp(key)}>
            <span className="min-w-0 flex-1">
              <span className="block font-medium">{termName(key)}</span>
              {hints && <span className="block text-muted-foreground">{texts[key].hint}</span>}
            </span>
            <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          </button>
        </li>
      ))}
    </ul>
  )
}

function Heading({ children }: { children: ReactNode }) {
  return <h3 className="pt-4 pb-1 text-xs text-muted-foreground">{children}</h3>
}

function Keys({ title, lines }: { title: string; lines: KeyLine[] }) {
  return (
    <>
      <h4 className="pt-2 text-xs text-muted-foreground">{title}</h4>
      <dl>
        {lines.map((line) => (
          <div key={line.keys} className="flex gap-2 py-1">
            <dt className="price w-24 shrink-0">{line.keys}</dt>
            <dd>{line.does}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}

/** Puts the question into the copilot's field. Nothing is sent. */
function ask(question: string) {
  useCopilot.getState().ask(question)
  closeHelp('copilot')
  useUi.getState().setCopilotOpen(true)
}

const OTHER_DIALOG =
  '[data-slot="dialog-content"], [data-slot="alert-dialog-content"], [data-bottom-sheet]'

function AskButton({ question, children }: { question: string; children: ReactNode }) {
  // Beside a dialog the copilot would open behind it, where nothing can be pressed.
  const phone = useIsPhone()
  if (!phone && document.querySelector(OTHER_DIALOG)) {
    return <p className="text-muted-foreground">Close this window to ask the copilot.</p>
  }
  return (
    <Button variant="outline" className="min-h-10 self-start" onClick={() => ask(question)}>
      <Bot aria-hidden />
      {children}
    </Button>
  )
}

function Start({ texts }: { texts: Texts }) {
  const phone = useIsPhone()
  const screen = screenOf(useLocation().pathname)
  const { first, rest } = onScreen(screen, texts)
  const groups = new Map<TermGroup, TermKey[]>()
  for (const key of KEYS) {
    const { group } = texts[key]
    groups.set(group, [...(groups.get(group) ?? []), key])
  }
  return (
    <>
      <Heading>On this screen: {SCREEN_INFO[screen].name}</Heading>
      <Words keys={first} texts={texts} hints />
      {rest.length > 0 && (
        <Fold
          id={`help-screen-${screen}`}
          title="More words on this screen"
          summary={`${rest.length} words`}
          pro="closed"
        >
          <Words keys={rest} texts={texts} />
        </Fold>
      )}

      <Heading>What the app does</Heading>
      <ul className="list-disc space-y-1 pl-4 text-sm">
        <li>It reads price charts and says at which price a reading is wrong.</li>
        <li>It never places orders and cannot move your money.</li>
        <li>A wave count is a way to read the past moves, not a forecast.</li>
      </ul>

      <Heading>How to read the chart</Heading>
      <ol className="list-decimal space-y-1 pl-4 text-sm">
        <li>
          Each bar is one candle. Green ended higher than it started, red lower (blue and orange in
          the colour-blind palette).
        </li>
        <li>The newest candle is on the right. It still moves until it ends.</li>
        <li>
          The main wave count is the reading ranked first. Past “Invalid below” or “Invalid above”
          it is wrong.
        </li>
        <li>“Target 1” is an area the wave could reach, if the count is right.</li>
        <li>
          Levels named “Your” (or “Long” and “Short”) are your own trade at Bybit. “Plan” levels are
          ideas, not orders.
        </li>
      </ol>

      <Heading>All words</Heading>
      {[...groups].map(([group, keys]) => (
        <Fold
          key={group}
          id={`help-group-${group}`}
          title={group}
          summary={`${keys.length} words`}
          pro="closed"
        >
          <Words keys={keys} texts={texts} />
        </Fold>
      ))}
      {!phone && (
        <Fold id="help-keys" title="Keyboard" pro="closed">
          <div className="text-sm">
            <Keys title="Anywhere" lines={appKeys()} />
            <Keys title="With the chart in focus" lines={Object.values(chartKeys)} />
          </div>
        </Fold>
      )}
    </>
  )
}

function Word({ term, texts }: { term: TermKey; texts: Texts }) {
  const { hint, more, related, used } = texts[term]
  const location = useLocation()
  const phone = useIsPhone()
  const heading = useRef<HTMLHeadingElement>(null)
  const name = termName(term)
  // The button that led here is gone: the focus goes to the word's name.
  useEffect(() => heading.current?.focus(), [term])

  const here = screenOf(location.pathname)
  const target = showScreen(used, here)
  const info = SCREEN_INFO[target]
  const show = () => {
    // A phone's sheets would lie over the screen it goes to.
    if (phone) {
      useUi.getState().setDetailSheetOpen(false)
      useUi.getState().setMarketSheetOpen(false)
      useUi.getState().setCopilotOpen(false)
    }
    if (target === here) return closeHelp()
    closeHelp('main', info.path)
  }

  return (
    <div className="flex flex-col gap-3 pt-3 text-sm">
      <Button variant="ghost" className="min-h-10 self-start" onClick={() => showHelp()}>
        <ArrowLeft aria-hidden />
        All words
      </Button>
      <h3 ref={heading} tabIndex={-1} className="text-base font-medium outline-none">
        {name}
      </h3>
      <p>{hint}</p>
      {more && <p className="text-muted-foreground">{more}</p>}
      {EXAMPLES[term] && (
        <p className="rounded-lg border p-3">
          <span className="block text-xs text-muted-foreground">Example, with made-up numbers</span>
          {EXAMPLES[term]}
        </p>
      )}
      {related && related.length > 0 && (
        <div>
          <h4 className="pb-1 text-xs text-muted-foreground">Related words</h4>
          <div className="flex flex-wrap gap-2">
            {related
              .filter((key) => KEYS.includes(key))
              .map((key) => (
                <Button
                  key={key}
                  variant="outline"
                  className="min-h-10"
                  onClick={() => showHelp(key)}
                >
                  {termName(key)}
                </Button>
              ))}
          </div>
        </div>
      )}
      {/* A word that stands everywhere has no screen to go to. */}
      {used.length < Object.keys(SCREEN_INFO).length && !NOT_SHOWN.includes(term) && (
        <div className="flex flex-col gap-1">
          <Button className="min-h-10 self-start" onClick={show}>
            Show me
          </Button>
          <p className="text-xs text-muted-foreground">
            {target === here ? 'On this screen. ' : `Opens ${info.name}. `}
            {info.expect}
          </p>
        </div>
      )}
      <AskButton question={`What does “${name}” mean, and what does it say about my chart?`}>
        Ask the copilot about this
      </AskButton>
    </div>
  )
}

/** The loaded texts; `failed` when they could not be fetched. */
function useTexts() {
  const [state, setState] = useState<{ texts?: Texts; failed?: Error }>({})
  useEffect(() => {
    let live = true
    loadTermTexts().then(
      (texts) => live && setState({ texts }),
      (failed: Error) => live && setState({ failed }),
    )
    return () => {
      live = false
    }
  }, [])
  return state
}

/** The body of the help panel: a search, then the start page, the results or one word. */
export default function HelpPanel() {
  const term = useHelp((s) => s.term)
  const phone = useIsPhone()
  const { texts, failed } = useTexts()
  const [query, setQuery] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const body = useRef<HTMLDivElement>(null)
  // Another word asked for, from here or from a hint: the search makes way for it.
  const [shown, setShown] = useState(term)
  if (shown !== term) {
    setShown(term)
    setQuery('')
  }
  // Not on a phone: the on-screen keyboard would cover the words.
  const ready = texts !== undefined
  useEffect(() => {
    if (ready && !phone && useHelp.getState().term === null) input.current?.focus()
  }, [ready, phone, term])
  useEffect(() => {
    if (body.current) body.current.scrollTop = 0
  }, [term, query])

  if (failed) return <ErrorState compact error={failed} onRetry={reloadPage} />
  if (!texts)
    return (
      <p role="status" className="p-4 text-sm">
        Loading…
      </p>
    )
  const searching = query.trim() !== ''
  const found = searching ? searchTerms(query, texts) : []
  return (
    <>
      <div className="relative shrink-0 px-4 pt-3">
        <Search
          aria-hidden
          className="pointer-events-none absolute top-6 left-7 size-4 text-muted-foreground"
        />
        <Input
          ref={input}
          type="search"
          aria-label="Search the words"
          placeholder="Search a word, for example FVG"
          className="h-10 pl-10"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </div>
      <div ref={body} className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
        <p role="status" className="sr-only">
          {searching ? `${found.length} words found` : ''}
        </p>
        {searching ? (
          found.length > 0 ? (
            <div className="pt-2">
              <Words keys={found} texts={texts} hints />
            </div>
          ) : (
            <div className="flex flex-col gap-3 pt-4 text-sm">
              <p>No word found. Try another one, or ask the copilot.</p>
              <AskButton question={`What does “${query.trim()}” mean?`}>Ask the copilot</AskButton>
            </div>
          )
        ) : term ? (
          <Word term={term} texts={texts} />
        ) : (
          <Start texts={texts} />
        )}
      </div>
    </>
  )
}
