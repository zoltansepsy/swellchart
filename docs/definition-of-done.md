# Definition of done for v1

The one place that says what v1 still needs, and from whom. The items are the specification's
([Definition of done](technical-specification.md#definition-of-done-for-v1)), shortened. As of
2026-12-24.

`Done`: met and shown below. `Built, waiting for the owner`: the code is there, and something only
the owner can give is missing. `Open`: work or a measurement is left. Where the owner has changed a
criterion, the row says so.

| Item | Status | Evidence | What is missing |
| --- | --- | --- | --- |
| BTC CME gap ledger from Dec 2017, every seed level matched within 0.5% or explained | Done | Bitcoin's history from 2017-12-17 is bought, stored and archived (2026-12-23): 109 contracts, 107 rolls. After the first live poll: 1,662 gaps, 1,638 filled, 22 partly, 2 open. The reconciliation with the seed list is done and every difference explained ([decisions](decisions.md)); `test_seed_match.py`, `test_gap_ledger.py` | |
| Maintenance-window gaps and ES, NQ, GC, CL gaps, daily without errors | Open. **ES, NQ, GC, CL: changed by the owner** | `test_session_gaps.py`, `test_cme_jobs.py`; Bitcoin's live feed runs in production since 2026-12-23 20:32 UTC, about 8 hours late | The owner chose Bitcoin only (#80), so the other four are not polled. For Bitcoin: a few days without errors in the worker's log |
| FVGs on 1h, 4h and 1d for the BTC perpetual | Done | `gaps.fvg_timeframes` (15m, 1h, 4h, 1d); `test_fvg.py`, `test_fvg_step.py` | |
| A valid count per timeframe (1w, 1d, 4h, 1h), with invalidation and targets; a full refresh under 10 s on the worker | Open | The weekly search's crash is fixed and live since 2026-12-23 (#73). Measured on the development server: all five timeframes about 9 s; the worker is about 1.75 times slower ([decisions](decisions.md)) | Read the refresh time from the worker's log. A restart of all timeframes is about 16 s by the estimate, above the spec's 10 s; an ordinary bar takes about 1 s |
| Zero hard-rule violations in the property tests | Done | `test_waves_properties.py`, `test_waves_search_properties.py`, in CI | |
| Trade cards with sizing and liquidation check; Telegram alerts end to end | Built, waiting for the owner | `test_planner_*.py`, `test_sizing_properties.py`, `test_alert_*.py`; a plan from live event to closed journal in the end-to-end run (`web/e2e`) | The owner links Telegram and confirms one real alert. No test calls Telegram |
| Backtest report for 2018 to date with a calibration curve | Open | Backtester, calibration and the report screen (#28, #29, #30) are live; the crypto and CME histories are loaded | The first full backtest (1w, 1d, 4h, 1h; 2018-01-01 to 2026-12-23) has run since 2026-12-23 20:40 UTC and has not finished; then fit and apply a calibration |
| Copilot passes the 20 scripted questions | Done | Offline in CI (`test_copilot_scripted.py`). Live on 2026-12-23 at bf765e9: 20 of 20 answered and every number check passed; the one failing test was a wrong assertion, fixed since | |
| Two users operate independently, and the isolation tests pass | Done | `test_isolation_registry.py`, `test_isolation_pg.py` in CI; the end-to-end run | |
| Every screen matches its approved mockup in both themes at 390 px and 1440 px and meets the UX quality bar | Open | Storybook stories with screenshot tests stand in for mockups; charts have text summaries; the backtest report screen is live (#30) | **Lighthouse mobile 90 is met on sign-in, not on the signed-in app** ([measurements](#load-time-and-panning)); the first chart render under 2 s on 4G is not met in the lab and not measured on 4G. Then the owner's sign-off, the phone measurement and the device checks below |
| Running on Vercel, Railway and Supabase, with TOTP sign-in, the heartbeat alert and the 1m archive | Built, waiting for the owner | Live: Supabase on Pro since 2026-12-23, Railway on Hobby. First archive run on 2026-12-23: 24 files, none failed. The end-to-end run signs in with TOTP | `HEALTHCHECK_PING_URL` is not set, so there is no heartbeat alert yet ([runbook](runbook.md#telegram-and-healthchecksio)) |

## Load time and panning

Measured on 2026-12-24 on the development server, against a local build and local Supabase, not
production (Lighthouse 13.9.1, mobile, simulated throttling unless said; [decisions](decisions.md)).

- [x] Lighthouse mobile 90 or more, sign-in: 96 (91 to 98), simulated. With applied throttling: 77
  (76 to 78).
- [ ] Lighthouse mobile 90 or more, signed-in chart: 74 (64 to 74), simulated; its largest paint of
  0.9 s is too low to be real, as the 390 kB of script alone takes about 2 s at its 1.6 Mbit/s. With
  applied throttling: 45 (45 to 51), against 37 (37 to 38) on `main` (the PR review's 3 runs each).
  Largest remaining cost: the script, then the candles.
- [ ] First chart render under 2 s on 4G: not measured on a real 4G network. With 4G emulated (9
  Mbit/s, 170 ms, CPU 4x) the first candles show at 3.3 s; the largest paint, the instrument's name,
  at 2.1 s. On Lighthouse's slow 4G: 6.2 s and 5.0 s.
- [ ] 60 fps panning on a mid-range phone: not measured. Panning 50,000 bars with every overlay in
  software rendering spends most of a frame in the browser's drawing, which says little about a phone.

**Owner: on a mid-range Android phone**

1. Phone: Settings › About phone, tap the build number seven times; turn on USB debugging; connect it
   to a computer with Chrome.
2. Phone: open the live app in Chrome and sign in. Computer: `chrome://inspect/#devices`, "Inspect" on
   the app's tab.
3. Chart on 15m. Pan back into history until at least 50,000 bars are loaded (the chart's text summary
   gives the count). Turn on every pane (volume, RSI, MACD), the counts, gaps, FVGs, pivots, and open
   a plan so that it is drawn.
4. DevTools › Performance, CPU and network unthrottled: record, pan back and forth for 10 s, stop.
5. Read off the frames track: the share of frames at 16.7 ms or less (the bar is 60 fps: nearly all),
   the longest frame, and in "Bottom-up" whether scripting or painting and GPU take most of the time.

**Owner: first chart render on 4G**

1. Same phone on mobile data (4G, Wi-Fi off), signed in. In DevTools tick "Disable cache" (Network)
   and "Bypass for network" (Application › Service workers). Do not clear the site data: it signs you
   out.
2. Performance tab: record, reload `/chart`, stop when the candles show.
3. Read off the time from navigation start to the frame with candles (the bar: under 2 s), three times.

## Needs the owner

- `HEALTHCHECK_PING_URL` on the worker.
- Whether to measure gaps from CME's settlement price, as the seed list does (the last trade until then).
- Five to ten hand-labelled wave counts for the golden tests
  (`backend/tests/golden/waves/README.md`).
- Sign-off on the screens.
- A first backup by hand, and a copy of the archive ([runbook](runbook.md#backups)).
- A real account equity figure in Settings › Risk.
- `ANTHROPIC_API_KEY` on the worker, if the daily brief should open with a sentence.

## After v1

The members' own Bybit accounts are not part of v1: the sync is deployed (#35), but no account is
connected yet; #36, #37 and #85 are in work. With the relay (#85), `BYBIT_RELAY_*` goes on the worker and the relay's
address in `WORKER_OUTBOUND_IPS` ([runbook](runbook.md#variables-per-service)).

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
