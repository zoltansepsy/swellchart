# Definition of done for v1

The one place that says what v1 still needs, and from whom. The items are the specification's
([Definition of done](technical-specification.md#definition-of-done-for-v1)), shortened. As of
2026-12-23.

`Done`: met and shown below. `Built, waiting for the owner`: the code is there, and something only
the owner can give is missing. `Open`: work or a measurement is left.

| Item | Status | Evidence | What is missing |
| --- | --- | --- | --- |
| BTC CME gap ledger from Dec 2017, every seed level matched within 0.5% or explained | Built, waiting for the owner | Ledger, seed loading and reconciliation report (`GET /gaps/reconciliation`); `test_seed_match.py`, `test_gap_ledger.py` | A Databento key and budget, the backfill, and the seed list's gap convention |
| Maintenance-window gaps and ES, NQ, GC, CL gaps, daily without errors | Built, waiting for the owner | `test_session_gaps.py`, `test_cme_jobs.py` | The same key; then a few days without errors in the worker's log |
| FVGs on 1h, 4h and 1d for the BTC perpetual | Done | `gaps.fvg_timeframes` (15m, 1h, 4h, 1d); `test_fvg.py`, `test_fvg_step.py` | |
| A valid count per timeframe (1w, 1d, 4h, 1h), with invalidation and targets; a full refresh under 10 s on the worker | Open | The weekly search's crash is fixed and live since 2026-12-23 (#73). Measured on the development server: all five timeframes about 9 s; the worker is about 1.75 times slower ([decisions](decisions.md)) | Read the refresh time from the worker's log. A restart of all timeframes is about 16 s by the estimate, above the spec's 10 s; an ordinary bar takes about 1 s |
| Zero hard-rule violations in the property tests | Done | `test_waves_properties.py`, `test_waves_search_properties.py`, in CI | |
| Trade cards with sizing and liquidation check; Telegram alerts end to end | Built, waiting for the owner | `test_planner_*.py`, `test_sizing_properties.py`, `test_alert_*.py`; a plan from live event to closed journal in the end-to-end run (`web/e2e`) | The owner links Telegram and confirms one real alert. No test calls Telegram |
| Backtest report for 2018 to date with a calibration curve | Open | Backtester and calibration (#28, #29); the report screen is #30 | Older history is still being loaded; the first full backtest has not run; then fit and apply a calibration |
| Copilot passes the 20 scripted questions | Built, waiting for the owner | Offline in CI (`test_copilot_scripted.py`). Live on 2026-12-22: 16 of 20; the 4 failures were the tests' assertions, changed in part 2 of #34 | A new live run, about $1 |
| Two users operate independently, and the isolation tests pass | Done | `test_isolation_registry.py`, `test_isolation_pg.py` in CI; the end-to-end run | |
| Every screen matches its approved mockup in both themes at 390 px and 1440 px and meets the UX quality bar | Built, waiting for the owner | Storybook stories with screenshot tests stand in for mockups; charts have text summaries | The owner's sign-off. Lighthouse 90 and the first chart render under 2 s on 4G are not measured yet (part 4 of #34); the device checks below |
| Running on Vercel, Railway and Supabase, with TOTP sign-in, the heartbeat alert and the 1m archive | Built, waiting for the owner | Live. First archive run on 2026-12-23: 24 files, none failed. The end-to-end run signs in with TOTP | `HEALTHCHECK_PING_URL` is not set, so there is no heartbeat alert yet ([runbook](runbook.md#telegram-and-healthchecksio)) |

## Needs the owner

- `HEALTHCHECK_PING_URL` on the worker.
- A Databento key and a budget.
- Five to ten hand-labelled wave counts for the golden tests
  (`backend/tests/golden/waves/README.md`).
- Sign-off on the screens.
- The Supabase Pro plan (around 2026-12-24), and a first backup by hand
  ([runbook](runbook.md#backups)).
- A real account equity figure in Settings › Risk.
- One live copilot run (about $1).
- `ANTHROPIC_API_KEY` on the worker, if the daily brief should open with a sentence.

## Known and accepted

- In a copilot answer, a quote of several lines with a figure shows its later `>` as text, and `+`
  bullets with figures run into one paragraph. No sign or number is lost.
- A question asked twice during a deploy may be answered twice; it is saved once.
- Diagonals and combinations are off until the first calibration: both miss the "top 3 in 70% of
  runs" gate.
- Not tried on a real iPhone, in Safari or with a screen reader. Ten minutes each:

  **iPhone (Safari)**
  1. Sign in with password and authenticator code; add the app to the home screen and open it there.
  2. Chart: pan, pinch to zoom, hold for the crosshair; turn the phone sideways and back.
  3. Open the bottom sheet, drag it to each height, close it.
  4. Plans: open a plan, mark it taken with a price (the keyboard must not hide Save).
  5. Copilot: ask one question; the field stays above the keyboard.

  **Safari on a Mac**
  1. Sign in; each screen opens in light and dark.
  2. Chart with every overlay: pan and zoom; the price axis and legend stay readable.
  3. ⌘K opens the palette; Escape closes it and returns the focus.
  4. Change a setting, save, reload.

  **Screen reader (VoiceOver or NVDA)**
  1. Sign in using only the keyboard; the code field is announced.
  2. Move by headings through each screen.
  3. The chart reads a summary; its values can be stepped with the arrow keys.
  4. Plans: a plan's entry, stop and targets are read in order; marking it taken is announced.
  5. A dialog (invite a member) takes the focus and gives it back.
