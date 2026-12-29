# Swellchart: technical specification

Dec 21, 2026 · @Zoltan

## Overview

Swellchart is a web app for a small invite-only group of traders. It reads market data, keeps a ledger of open price gaps, generates competing Elliott Wave counts across timeframes, and turns each count into a trade plan whose stop sits at the price that invalidates the count. It suggests and alerts. It never places orders. The market analysis is shared by everyone; each user's settings, plans, journal and alerts are their own.

This document is written for a coding agent. Follow the milestones in order, use the defaults in the last section wherever the owner has not decided, and log every assumption you make in `docs/decisions.md`.

### Decisions already taken

| Topic | Decision |
| --- | --- |
| Chart input | OHLCV market data pulled from APIs and analysed in code. No screenshot or vision input in v1. |
| Users | A small invite-only group: the owner as admin, plus traders the owner invites (first, a trader friend who tests it). Market analysis is shared; settings for risk and alerts, plans, journal, alerts, copilot chats and the exchange account are per user, and no user sees another's. No public sign-up, no billing (see Users and access). |
| Execution | Suggest and alert only. No order placement, no exchange API keys with trade permission. This still holds once the Bybit account is connected. |
| Exchange account | Bybit. The owner trades from their main account, in isolated margin mode; each invited user connects their own. After v1, a read-only Bybit integration syncs each user's equity, positions and fills (see Bybit account sync). Plans already target the Bybit BTCUSDT perpetual. |
| Gap scope | Legacy open BTC CME gaps; gaps on CME markets that still close (ES, NQ, GC, CL and similar); gaps across CME crypto maintenance windows; fair value gaps (FVGs) on any chart. |
| First instrument | BTC. CME BTC futures for gaps; spot and perpetual for wave analysis and trade plans. Everything else is instrument-agnostic. |
| Interface | A professionally designed, responsive web app with polished charts, plus Telegram alerts. UX quality is a first-class requirement (see UI, alerts and API). |
| Hosting | Vercel for the web app, Railway for the API and worker, Supabase for the database, sign-in, live updates and file storage. |

### Core loop

1. Ingest candles for every watched instrument and timeframe.
2. Detect gaps and FVGs, and track how much of each has filled.
3. Detect swing pivots at several sensitivities.
4. Enumerate Elliott Wave counts that pass the hard rules, score them, keep the best per timeframe, and nest them across timeframes.
5. For each surviving count, compute target zones and the invalidation price.
6. For each user, turn qualifying counts into trade plans with that user's risk settings: entry, stop, targets, size, leverage and a liquidation check.
7. Alert each user on their new plans, and on invalidations, targets reached and gap fills for the instruments they follow.
8. Explain any of it on request through an AI copilot that only reads the engine’s output.

### Out of scope for v1

- Order execution, exchange keys with trade or withdrawal permission, bots.
- Exchange account sync. The read-only Bybit integration follows v1 (see Bybit account sync).
- Public sign-up, SaaS, payments, and sharing plans or journals between users.
- Reading chart screenshots.
- News, sentiment, on-chain data, options analytics.
- Native mobile apps.

## Domain facts the build must handle

Seven facts shape the design. Getting any of them wrong produces levels that look right and are not.

1. **CME crypto futures trade 24/7 since 29 May 2026** ([CME press release](https://www.cmegroup.com/media-room/press-releases/2026/6/01/cme_group_announceslaunchof247cryptocurrencyfuturesandoptionstra.html)). New BTC weekend gaps stopped forming on that date. The remaining breaks are a daily window Monday to Friday, 4:00:00 to 4:02:00 p.m. CT, and a Saturday window, 2:00 to 4:00 a.m. CT; Sunday startup no longer exists ([CME 24/7 overview](https://www.cmegroup.com/markets/cryptocurrencies/files/client-facing-cryptocurrency-futures-and-options-expansion-to-24-7-trading.pdf)). Store these windows as dated config, not code, because CME can change them again.
2. **Other CME markets still close.** Equity index, metals and energy futures keep a weekend close and a daily maintenance break, so they still gap. Load each product’s session schedule from config and verify it against CME’s published hours before enabling the product.
3. **Futures are not spot.** BTC1! trades at a premium or discount to spot (the basis). A CME gap level is a futures price. To act on it with a perpetual or spot order, convert it with the current basis, and show the user both numbers.
4. **Continuous contracts roll.** BTC1! switches to the next monthly contract near expiry, which creates a price jump that is not a gap. Detect gaps within one contract across a break, never across a roll. Track fills on the unadjusted front-month series, because that is the convention traders use on TradingView’s BTC1!.
5. **Circulating fill statistics are unverified.** Figures such as “55% fill within 24 hours, 96% eventually” come from unsourced posts. The app computes its own fill statistics from its ledger and always shows the sample size.
6. **Elliott Wave counts are not unique.** Several valid counts coexist on any chart. The engine enumerates the counts that pass the hard rules, ranks them, and attaches the price that kills each one. Its confidence numbers are rankings, not probabilities, until a backtest calibrates them.
7. **Pivots repaint.** A swing high is only known after price has moved away from it. Every pivot carries the time it was confirmed, and an analysis as of time T may only use pivots confirmed by T. This rule is what keeps backtests honest.

## System architecture

Two Railway services share one Supabase Postgres database: a worker that runs the analysis pipeline on every closed bar, and an API that serves results to the web app on Vercel and to the copilot.

*Diagram: One worker pipeline produces everything the UI and copilot read (architecture · sources, worker pipeline, database, API and clients)*

The worker writes every result to Postgres and adds a row to the event table; Supabase Realtime pushes those rows to the web app, so no WebSocket server of our own is needed. The backtester imports the same pipeline code, so live and historical results come from one implementation.

### Stack

| Layer | Choice |
| --- | --- |
| Language | Python 3.12 for backend and engines; TypeScript for the frontend |
| API | FastAPI, Pydantic v2 |
| Worker | One process with APScheduler; one job per instrument and timeframe |
| Database | Supabase Postgres 17 with native monthly partitions (pg\_partman); 1m history archived as Parquet in Supabase Storage |
| Numerics | Polars or pandas, NumPy; Numba only where profiling shows a hot loop |
| Market data | `ccxt`, `databento` Python client |
| Frontend | React, TypeScript, Vite, Tailwind CSS, shadcn/ui, Lightweight Charts v5 (details under UI, alerts and API) |
| Alerts | Telegram Bot API |
| AI | Anthropic API with tool use |
| Deployment | Vercel: web app, with a preview deployment per pull request. Railway: api and worker services (worker default 4 vCPU, 8 GB), plus a backtest service started on demand so backtests never slow live analysis. Supabase Pro: Postgres, Auth, Realtime, Storage and backups. Local development: Docker Compose plus the Supabase CLI. |
| Secrets | Each platform’s own secret store: Railway variables hold the Databento, Anthropic, Telegram and Supabase service keys; Vercel holds only the Supabase URL and public anon key. No exchange keys in v1. The Bybit key that follows v1 is read-only, is held only by the worker, and is checked on every start (see Bybit account sync). |

## Data layer

Store 1-minute candles as the base and derive every higher timeframe from them, so all modules see the same prices.

### Sources

| Data | Source | Notes |
| --- | --- | --- |
| CME futures 1m OHLCV: BTC, ES, NQ, GC, CL; ether (ETH, after v1) | [Databento](https://databento.com/futures) dataset GLBX.MDP3, schema `ohlcv-1m` | Covers all CME Globex futures since June 2010 ([docs](https://databento.com/docs/venues-and-datasets/glbx-mdp3.md)). Pull per-contract series plus continuous symbology for the front month. Usage-based pricing: call the client’s cost estimate before each backfill and log it. Backfill every product from 2017-12-01. Use MBT only to fill minutes missing from BTC, never as a second source of gaps, and MET the same way for ETH (from 2021-02-07; MET from 2021-12-05). Ether futures are hidden until the screens can show a second asset. |
| Crypto spot and perpetual 1m OHLCV, funding rate, mark price, maintenance margin tiers | Exchanges through `ccxt` (Binance, Bybit) | Spot BTCUSDT from Aug 2017; perpetual from its listing date. Ether (after v1): ETHUSDT spot and Bybit perpetual, candles only, hidden until the screens can show a second asset; no waves, fair value gaps, plans or alerts, and no funding, mark price or risk tiers. |
| Long BTC history for high-degree counts | Bitstamp daily through `ccxt` | Back to 2011, needed for cycle-degree counts. |
| Live crypto prices | Exchange WebSocket through `ccxt` | Drives plan triggers and alerts. |
| Live CME prices | Databento live if subscribed; otherwise poll the historical API every 15 minutes | Gap fills do not need sub-minute latency. |
| Long/short account ratio of the BTCUSDT perpetual (after v1) | Binance futures or Bybit, public endpoints | Hourly; the source is one shared setting, never mixed (see Market context). |
| BTC implied volatility index (after v1) | Deribit, public endpoint | Hourly (see Market context). |
| News headlines (after v1) | Free RSS and Atom feeds: CoinDesk, The Defiant, Federal Reserve, BEA, SEC, CFTC, Coinbase status | Headline, link, times and the feed's own short summary. Context only (see News). |
| Pushed headlines and posts (after v1, off unless switched on) | Tree News (Tree of Alpha) websocket, with its operator's agreement | The one feed that carries social media. Context only (see News). |
| US release dates: Fed statements, CPI, jobs report | The Federal Reserve's meeting calendar and the BLS schedule pages | Read weekly; a page can be loaded by hand when a site refuses (see Market context). |
| Total crypto market cap, Bitcoin's and ether's shares (after v1) | CoinMarketCap's web site address (no key, not a documented API); CoinLore's public address as a spare | Samples every five minutes, not trades; CoinMarketCap from 2017-08-17 (see Total crypto market cap). |

### Storage

Supabase Postgres 17 on the Pro plan: 8 GB of disk is included and extra disk is billed per GB; the free plan’s 500 MB is too small ([pricing](https://supabase.com/docs/pricing)). TimescaleDB is not available on Supabase’s Postgres 17 ([Supabase docs](https://supabase.com/docs/guides/database/extensions/timescaledb)), so candles use native monthly partitions managed by pg\_partman ([migration guide](https://supabase.com/docs/guides/database/migrating-to-pg-partman)).

Keep the last 90 days of 1m bars and every bar of 15m and above in Postgres. Store the full 1m history as monthly Parquet files in Supabase Storage; the backtester and gap backfills read them with DuckDB or Polars. This keeps the database far below the included disk.

### Resampling

Timeframes: 15m, 1h, 4h, 1d, 1w. Align to UTC; weeks start Monday 00:00 UTC. CME series also keep their own session-aligned daily bars for gap work. Never resample across a contract roll.

### Data quality

- Reject bars with impossible values: high below low, open or close outside the range, zero or negative prices.
- Flag a bar as a spike when its range exceeds 10 × ATR(14) and the same minute on another venue does not confirm it. Flagged bars are kept but never create gaps, pivots or fills.
- Log missing minutes on liquid instruments and re-fetch them once; holes that remain are shown in the UI.
- Mark a feed stale when no bar arrives for two bar-lengths during trading hours. Alerts that depend on a stale feed pause until it recovers.

### Core tables

| Table | Key columns |
| --- | --- |
| `instrument` | id, symbol, venue, kind (spot, perp, future, continuous), tick\_size, multiplier, session\_profile\_id |
| `candle` | instrument\_id, tf, ts\_open, o, h, l, c, v, contract\_symbol |
| `contract_roll` | continuous\_id, ts, from\_contract, to\_contract, last\_price\_from, first\_price\_to |
| `session_profile` | id, valid\_from, valid\_to, break windows (weekday, start, end, timezone) |
| `session_break` | instrument\_id, contract\_symbol, ts\_close, ts\_reopen, kind (weekend, daily\_maint, sat\_maint, holiday, unscheduled), last\_price\_before, first\_price\_after |
| `gap` | id, instrument\_id, kind (cme\_session, maintenance, fvg), tier (primary, minor), tf, formed\_at, direction, zone\_low, zone\_high, fill\_target, contract\_symbol, basis\_at\_formation, status (open, partial, filled), fill\_pct, filled\_at, source (computed, seed), notes |
| `pivot` | instrument\_id, tf, sensitivity\_id, ts, price, kind (H, L), confirmed\_at |
| `scenario` | id, instrument\_id, tf, degree, pattern, direction, labels (jsonb), status, score, relative\_confidence, score\_breakdown (jsonb), invalidation (jsonb), targets (jsonb), parent\_id, as\_of, engine\_version, settings\_hash |
| `scenario_event` | scenario\_id, ts, type (created, rescored, target\_hit, invalidated, completed, superseded), payload |
| `trade_plan` | id, user\_id, scenario\_id, instrument\_id, side, setup\_type, entry (jsonb), stop, targets (jsonb), rr\_tp1, qty, leverage, liq\_price, risk\_usd, status, expires\_at |
| `journal` | user\_id, trade\_plan\_id, taken, fill\_price, exit\_price, notes |
| `alert` | id, user\_id, type, ref\_id, channel, sent\_at, payload |
| `analysis_settings` | single JSON row of shared overrides (see config defaults) |
| `user_settings` | user\_id, JSON overrides of that user's personal settings |
| `user_watchlist` | user\_id, instrument\_id: which analysed instruments a user follows |
| `private.app_user` | user\_id (a Supabase Auth user), role (admin, trader), display\_name, must\_change\_password, one\_time\_password\_digest |
| `road_map` | id, user\_id, instrument\_id, name, reversal, revision, status (active, done, cancelled), active stage and its progress, evaluated\_through (see Road maps) |
| `news_headline` | source, item\_key, version, title, summary, link, published\_at, received\_at, seen\_after, live, listed\_at, kind, author, relayed\_at, repeat\_of (all frozen); about, topic, held\_back (derived). The link may be empty only for `tree`; the five newest columns are empty for the other sources |
| `news_source` | source, tried\_at, read\_at, next\_try\_at, error, failures, etag, last\_modified |
| `road_map_stage` | road\_map\_id, user\_id, number, direction, zone low and high, window dates, note, typed cancel levels, entered\_at, extreme, done\_at, done\_by |
| `trend_filter_day` | instrument\_id, day, close, votes\_up, score, volatility, wanted, size\_limit (see Trend filter) |
| `release_event` | event (fomc\_statement, cpi, jobs\_report), ts: when it is due |
| `release_source` | event, tried\_at, read\_at, error: how each schedule page was last read |
| `market_metric` | metric (long\_short, implied\_volatility), source (binance, bybit, deribit), ts, value, fetched\_at (when that value was first stored): hourly, never deleted |
| `market_metric_source` | metric, source, tried\_at, read\_at, error: how each series was last read |
| `price_move` | instrument\_id, direction, window\_minutes, started\_at, ended\_at, from\_price, to\_price, size, usual, threshold, detected\_at, tree\_connected; shared, one for a market and minute, kept |
| `price_move_headline` | move\_id, headline\_id (the item's first version), at\_detection; goes with the headline |
| `market_cap_sample` | source (coinmarketcap, coinlore), ts, total\_usd, btc\_percent, eth\_percent (a share is null when unknown): a sample every five minutes, about a million rows, never deleted; the key (source, ts) is its only index |
| `market_cap_source` | source, tried\_at, read\_at, error, seen\_total and changed\_at (to tell when it stopped changing), held (a jump waiting to be confirmed) |
| event | id, ts, type (scenario, gap, plan, alert, health, road\_map, trend\_filter), ref\_id, user\_id (null for shared events), payload. Published to the web app through Supabase Realtime. |

Tables with a `user_id` hold one user's data (see Users and access); every other table is shared. Scenario rows are append-only snapshots keyed by `as_of`. Never update a snapshot in place; write a new one. Each snapshot records the engine version and a hash of the settings it ran with, which keeps history reproducible for the UI and the backtester.

## Gap module

One detector handles all session gaps (CME weekend, holiday and maintenance breaks on any CME product); a second handles FVGs. Both write to the `gap` table and share one fill tracker.

### Session gap detection

1. For each instrument, take the break windows from its `session_profile` valid at that date. Holiday closures come from CME’s published holiday calendar, stored as dated exceptions in the profile.
2. For each window, find the last trade before it opens and the first trade after it closes, both in the same contract. Do not infer breaks from missing 1m bars alone: quiet minutes also have no bars.
3. Gap size = first price after minus last price before. Record a gap if its size is at least the configured minimum for that break kind.
4. Zone = \[min, max\] of the two prices. Direction is up if the price after is higher. Fill target = the last price before the break (the prior close).
5. If the front-month contract changes across the break, measure the gap on the new contract’s own prices on both sides when it traded before the break; otherwise skip and log the break.
6. Flag empty stretches of 15 minutes or more inside expected trading hours as `unscheduled` breaks for manual review. Do not create gaps from them automatically.

This one algorithm covers legacy BTC weekend gaps (Dec 2017 to 29 May 2026), the post-24/7 crypto maintenance windows, and weekend and daily breaks on ES, NQ, GC and CL.

Gaps come in two tiers. **Primary:** weekend and holiday gaps, and gaps across the post-24/7 Saturday window. They show in the ledger and raise alerts by default. **Minor:** daily maintenance gaps, meaning the 2-minute crypto window, the 1-hour daily break before May 2026, and daily breaks on other markets. They are stored for statistics, hidden by default and never alerted unless enabled in Settings.

### Fill tracking

- Track on the unadjusted front-month continuous series, scanning 1m highs and lows after formation. A fill counts only when a trade inside one contract reaches the target: a price jump at a contract roll that crosses the target is not a fill.
- Up gap: filled when a low trades at or below the fill target. Down gap: filled when a high trades at or above it.
- `fill_pct` = deepest penetration into the zone divided by zone height; status moves open → partial → filled.
- Store `filled_at` and the maximum distance price travelled away from the zone before filling.

### Spot and perpetual equivalent

At formation, store the basis (CME price minus spot price at the same minute). In the UI and in trade plans, show the CME level and the level adjusted by the current basis, labelled as approximate because the basis drifts.

### Fair value gaps

- Bullish FVG at candle *i*: high of candle *i−2* is below the low of candle *i*. Zone = \[high *i−2*, low *i*\].
- Bearish FVG at candle *i*: low of candle *i−2* is above the high of candle *i*. Zone = \[high *i*, low *i−2*\].
- Keep only zones at least 0.25 × ATR(14) tall. Track on 15m, 1h, 4h and 1d by default.
- Fill rules as above, with the far edge as the fill target. Hide (do not delete) FVGs older than a per-timeframe bar limit.

### Fill statistics

Compute time-to-fill with a Kaplan–Meier survival curve, so open gaps count as not-yet-filled instead of being dropped. Report fill rates at 24 hours, 7, 30 and 90 days and to date, each with its sample size, split by market, gap kind, direction and size bucket.

### Seed list for reconciliation

The owner received this list of BTC CME gap levels from a trading contact a few months before December 2026. The contact marked two levels as no longer valid. Load it with `source = seed`, then produce a reconciliation report: for each seed level, the computed gap from the same week whose fill target is nearest, matched within 0.5%, its computed status, and whether they agree.

| Date on list (Monday, the reopen day) | Level (USD) | Status per seed list |
| --- | --- | --- |
| 2018-12-17 | 3,145 | Open |
| 2019-02-18 | 3,565 | Open |
| 2020-07-27 | 9,615 | Open |
| 2020-10-05 | 10,550 | Open |
| 2020-10-12 | 11,110 | Open |
| 2020-10-19 | 11,360 | Open |
| 2023-01-09 | 16,895 | Open |
| 2023-03-13 | 19,965 | Open |
| 2023-10-16 | 26,840 | Open |
| 2023-10-23 | 29,685 | Open |
| 2024-02-12 | 47,770 | Filled (marked invalid) |
| 2024-09-09 | 53,695 | Filled (marked invalid) |
| 2025-10-13 | 116,990 | Open |
| 2026-01-19 | 95,665 | Open |

The seed gives one price per gap, presumably the fill target. Computed gaps carry both edges, the direction and the contract, which the seed lacks.

### Links to the wave engine

An open gap or FVG whose fill target lies inside a projected target zone adds a confluence bonus to that scenario. An open gap just beyond an invalidation level is shown as a warning on the trade plan.

## Swing detection

Run a ZigZag at several reversal thresholds per instrument and timeframe; each threshold is a sensitivity level that roughly maps to one wave degree.

- **Thresholds.** ATR mode: reversal of k × ATR(14) with k in {1.5, 2.5, 4, 6}. Percent mode for long histories on 1d and 1w: {5, 10, 20, 35}%.
- **Price scale.** BTC grows exponentially, so use log prices for degrees spanning more than about a year (default: 1w and 1d at Primary degree and above) and linear prices below. Fibonacci ratios use the same scale as the pivots they measure. Make the scale a per-degree setting.
- **Confirmation.** A pivot is confirmed when price reverses by the threshold; `confirmed_at` is that bar’s timestamp. The last, unconfirmed leg is kept as a provisional extreme and labelled as such.
- **Intrabar order.** When one bar sets both a new high and a new low, use the 1m data inside it to decide which came first.
- **Output.** A strictly alternating H/L sequence per sensitivity level. On equal highs or lows, keep the first; a later bar replaces it only if it is more extreme.
- **Incremental updates.** On each closed bar, update only the tail of the sequence. Full recomputation is for backfills and backtests.

### Sensitivity levels per timeframe

Each timeframe runs three levels. The coarse level proposes waves at the timeframe’s higher default degree, the medium level at its lower degree, and the fine level only checks subwaves. ATR means ATR(14) on the same timeframe. All values are settings to calibrate.

| Timeframe | Coarse | Medium | Fine |
| --- | --- | --- | --- |
| 1w | 35% | 20% | 10% |
| 1d | 20% | 10% | 5% |
| 4h | 6 × ATR | 4 × ATR | 2.5 × ATR |
| 1h | 6 × ATR | 4 × ATR | 2.5 × ATR |
| 15m | 4 × ATR | 2.5 × ATR | 1.5 × ATR |

## Elliott Wave engine

The engine enumerates every count that passes the hard rules, scores the survivors against the guidelines, keeps the best few per timeframe, and nests them across timeframes into scenario trees.

### Pattern catalogue

| Pattern | Structure | Allowed position | Release |
| --- | --- | --- | --- |
| Impulse | 5-3-5-3-5 | Waves 1, 3, 5, A, C | v1 |
| Zigzag | 5-3-5 | Waves 2, 4, A, B, X, W, Y | v1 |
| Flat: regular, expanded, running | 3-3-5 | Waves 2, 4, B, X, W, Y | v1 |
| Leading diagonal | 5-3-5-3-5 or 3-3-3-3-3 | Waves 1, A | v2 |
| Ending diagonal | 3-3-3-3-3 | Waves 5, C | v2 |
| Contracting triangle | 3-3-3-3-3 | Waves 4, B, X, last leg of a combination | v2 |
| Double zigzag, double and triple three | W-X-Y(-X-Z) | Corrective positions | v2 |
| Expanding and barrier triangles | 3-3-3-3-3 | As contracting triangle | Later |

### Hard rules (reject the count)

Written for an upward pattern; mirror them for downward ones. P0…P5 are the wave end points, P0 the start. Lengths and ratios use the scenario’s price scale: log for log-scale degrees, linear otherwise.

| Pattern | Rule |
| --- | --- |
| Impulse | Wave 2 never moves below the start of wave 1 (P2 > P0). |
| Impulse | Wave 3 is never the shortest of waves 1, 3 and 5. |
| Impulse | Wave 4 never enters wave 1’s price territory (P4 > P1). |
| Impulse | Wave 3 ends beyond the end of wave 1 (P3 > P1). |
| Impulse | A truncated fifth (P5 below P3) is allowed only if wave 5 subdivides into five; otherwise reject. |
| Contracting diagonal | Wave 3 shorter than wave 1, wave 5 shorter than wave 3, wave 4 shorter than wave 2; the 1–3 and 2–4 lines converge. |
| Zigzag | Wave B retraces less than 100% of wave A; wave C ends beyond the end of wave A. |
| Flat | Wave B retraces at least 90% of wave A (Prechter’s rule; a setting allows Neely’s 61.8%). Running flat (C ends short of A’s end) is allowed but heavily penalised. |
| Contracting triangle | C does not pass A’s end, D does not pass B’s end, E does not pass C’s end; the A–C and B–D lines converge. |
| All | Subwaves must match the structure column above when lower-sensitivity pivots exist to check them. When they do not, the check becomes a score penalty instead of a rejection. |

### Guideline scores

Each guideline returns 0 to 1. Fibonacci closeness uses s = exp(−(Δ/σ)²), where Δ is the distance from the nearest preferred ratio and σ defaults to 0.05. Weights live in config and are tuned by the backtester.

| Pattern | Guideline | Preferred values |
| --- | --- | --- |
| Impulse | Wave 2 retracement of wave 1 | 0.5, 0.618 (accept 0.382 to 0.786) |
| Impulse | Wave 3 length vs wave 1 | 1.618, 2.618, 1.0 |
| Impulse | Wave 4 retracement of wave 3 | 0.236, 0.382 |
| Impulse | Wave 5 length | = wave 1; 0.618 × (wave 1 start to wave 3 end); 1.618 × wave 1 if wave 3 did not extend |
| Impulse | Alternation of waves 2 and 4 | One deep and fast, the other shallow and slow (compare depth and duration) |
| Impulse | Channel | Wave 5 ends near the parallel of the 2–4 line drawn through wave 3 (distance in ATR) |
| Impulse | Momentum | RSI(14) and MACD histogram peak in wave 3; divergence at the end of wave 5 |
| Impulse | Volume | Wave 3 volume at least wave 1 and wave 5 volume |
| Zigzag | C vs A | 1.0, 0.618, 1.618 |
| Zigzag | B retracement of A | 0.382 to 0.786 |
| Flat | B retracement of A | 0.9 to 1.05 (regular), 1.236 to 1.382 (expanded) |
| Flat | C vs A | 1.0 to 1.15 (regular), 1.618 (expanded) |
| Triangle | Each leg vs the previous | 0.618 to 0.8 |
| All | Subdivision quality | Internal pivot count fits 5 or 3 |
| All | Fit with parent | The count fits as a subwave of an active higher-degree scenario |
| All | Gap confluence | An open gap or FVG sits in a target zone |

Score = weighted mean of the guideline scores minus penalties. Relative confidence among competing counts on the same timeframe = softmax(score / T) over the stored top 20 counts on that timeframe, with T = 0.1 by default, labelled in the UI as the count’s “share of the ranking”, “a ranking, not a probability” (with a calibration, the measured figure stands beside it).

Every check that uses confidence reads the confidence of scenarios on their own timeframe, never a tree’s combined score. Plan filters use the scenario the plan trades; the opposing check adds up the scenarios on the parent timeframe.

### Search

1. Choose anchors: the most significant extremes in the lookback (largest swings, all-time high and low, major cycle lows), at most 8 per timeframe.
2. From each anchor, walk forward through the coarsest pivot sequence and assign labels by a pattern grammar, checking hard rules after every label so dead branches are pruned early.
3. A wave may span several pivots; the pivots inside it become candidate subwaves, checked against finer sensitivity levels.
4. The last wave may be unfinished. That is the main output: where price is now in the count (“wave 3 of (3) in progress”). With `waves.move_on_retrace` above 0 (off by default), a wave in progress has ended once price took back that share of a motive wave (78.6% of a corrective one), or made three swing legs without a new extreme, and less than 78.6% of that move is recovered where the latest leg ends; the count then gives way to its finished reading when that is valid, else it takes the soft invalidation penalty. Wave 3 or 5 of an impulse or leading diagonal, and wave C of a zigzag or flat, never end before passing the end of wave 1, 3 or A. A finished count stays while its correction runs; motive and corrective finished counts have their own places in the beam.
5. Keep a beam of the best 200 partial counts. Store the top 20 scenarios per timeframe, complete or in progress; show the top 5.
6. Merge duplicates: same labelled pivots, or pivots within one bar and one tick of each other.
7. Time budget: 5 seconds per instrument and timeframe on a refresh. Return the best found when the budget runs out and log it. Searches are incremental: when a new pivot is confirmed, extend the existing beam with it, and restart from the anchors only when the anchor set changes, or once a day.

### Degrees and timeframes

| Timeframe | Default degrees | Label style |
| --- | --- | --- |
| 1w | Cycle, Primary | I II III IV V; circled 1–5 |
| 1d | Primary, Intermediate | circled 1–5; (1)–(5) |
| 4h | Intermediate, Minor | (1)–(5); 1–5 |
| 1h | Minor, Minute | 1–5; i–v |
| 15m | Minute, Minuette | i–v; (i)–(v) |

Corrective waves use A B C, W X Y Z and A B C D E in the matching style. A child scenario must lie inside one wave of its parent in time and price, and must be a pattern that wave allows: a motive parent wave takes an impulse or diagonal child, a corrective one takes a corrective child. A scenario tree’s score combines its nodes’ scores (weighted geometric mean, weights per degree). When the top trees on different timeframes imply opposite next moves, show the conflict explicitly instead of hiding it.

### Lifecycle

- States: candidate, active, target\_hit, invalidated, completed, superseded.
- On each closed bar of a timeframe: extend the provisional last leg and check invalidation. Rerun the search, rescore and re-rank only when a new pivot is confirmed at any sensitivity level, and write a snapshot only when something changed.
- Invalidation trigger is configurable: a trade through the level (default for hard-rule levels) or a close beyond it.
- Every state change writes a `scenario_event` and may raise an alert.

### Output contract

The UI, alerts, trade planner and copilot all read this shape. Values below are placeholders.

```json
{
  "scenario_id": "btc-spot-1d-000123",
  "instrument": "BTCUSDT@binance-spot",
  "timeframe": "1d",
  "degree": "Intermediate",
  "pattern": "impulse",
  "direction": "up",
  "position": "wave (3) in progress",
  "waves": [
    {"label": "(1)", "start": {"ts": "<iso>", "price": 0}, "end": {"ts": "<iso>", "price": 0}, "confirmed": true},
    {"label": "(2)", "start": {}, "end": {}, "confirmed": true},
    {"label": "(3)", "start": {}, "end": {"provisional": true}}
  ],
  "invalidation": {"price": 0, "rule": "wave (2) below wave (1) start", "trigger": "trade_through"},
  "targets": [
    {"zone": [0, 0], "basis": ["(3) = 1.618 x (1)", "(3) = 2.618 x (1)"], "strength": 0.0, "confluence": ["CME gap fill target, 2025-10-13"]}
  ],
  "score": 0.0,
  "relative_confidence": 0.0,
  "score_breakdown": {"w2_retrace": 0.0, "w3_extension": 0.0, "momentum": 0.0},
  "parent_id": "btc-spot-1w-000045",
  "children": ["btc-spot-4h-000981"],
  "as_of": "<iso>"
}
```

## Targets, invalidation and confluence

Every active scenario carries one hard invalidation price, derived from its current position, and up to three target zones built from clustered Fibonacci projections.

### Invalidation by position

For upward patterns; mirror for downward ones.

| Current position | Hard invalidation |
| --- | --- |
| Impulse, in wave 2 | Below the start of wave 1 |
| Impulse, in wave 3 | Below the end of wave 2 |
| Impulse, in wave 4 | Below the end of wave 1 (overlap) |
| Impulse, in wave 5 | Below the end of wave 4 |
| Contracting diagonal, in wave 4 | Below the end of wave 2 |
| Downward zigzag, in wave B | Above the start of wave A |
| Downward zigzag, in wave C | Above the end of wave B |
| Flat, in wave B | Beyond 138.2% of wave A (practical limit; past it, recount as a new trend) |
| Contracting triangle, in wave D / E | Beyond the end of wave B / wave C |

In waves 3 and 5 the listed level kills the labelled end of the previous wave, not the whole count. When it breaks, supersede the scenario with one where wave 2 (or 4) is still extending; that scenario’s hard limit is the start of wave 1 (or the end of wave 1).

Also compute a **soft invalidation**: a level where the count survives the rules but becomes unlikely, for example wave 3 stalling below 1.0 × wave 1 while momentum fades. Crossing it downgrades the score; it does not kill the scenario.

### Target zones

1. List every projection that applies to the wave in progress. Wave 3: 1.0, 1.618, 2.618 × wave 1 from the end of wave 2. Wave 5: 0.618, 1.0, 1.618 × wave 1 from the end of wave 4, and 0.382, 0.618 × (start of 1 to end of 3) from the end of wave 4. Wave C: 0.618, 1.0, 1.618 × A from the end of B. Corrections: 0.236 to 0.786 retracements of the prior wave. With `waves.move_on_retrace` above 0, a finished impulse or diagonal whose correction runs has targets too: retracements of the whole pattern, the span of its wave 4 and, once a bounce of 38.2–78.6% is confirmed, C against A; a wave 2 or 4 in progress adds C against its own A, and wave 4 the span of subwave 4 of wave 3.
2. Add the same projections from the parent and child scenarios where they apply.
3. Cluster levels lying within 0.5% or 0.5 × ATR of each other, whichever is larger. Cluster strength = sum of the weights of its members.
4. Add confluence: open CME gap fill targets, open FVG zones and higher-timeframe targets inside a cluster raise its strength and are listed by name.
5. Return the three strongest clusters as zones, each with the projections that formed it.

Use the price scale of the scenario’s degree (log or linear) for every ratio.

## Trade planner

A trade plan is a scenario turned into numbers: entry, a stop just beyond the scenario’s invalidation price, targets from its zones, and a size that risks a fixed share of equity. Leverage is an output of sizing, never an input.

### Setup types

| Setup | Condition | Entry | Stop beyond | Targets |
| --- | --- | --- | --- | --- |
| Wave 3 after wave 2 | Wave 2 inside its 0.5–0.786 zone and a lower-degree five-wave move started | Limit in the zone, or stop order above the lower-degree wave (i) high | Start of wave 1 | Wave 3 zones |
| Wave 5 after wave 4 | Wave 4 at 0.236–0.382 with no overlap of wave 1 | Limit in the zone, or stop order on lower-degree breakout | End of wave 1 | Wave 5 zones |
| Wave C | Wave B ended in its retracement zone | Break of the lower-degree structure in the C direction | End of wave B | C zones |
| End of correction | Wave C or Y completed in a target cluster, ideally with gap confluence, and a lower-degree impulse has begun | Limit in lower-degree wave 2, or stop order after lower-degree waves 1 and 2 | Extreme of the correction | Next trend’s wave 1 and 3 projections |
| Triangle thrust | Wave E completed | Break of the B–D line | Extreme of wave E | Widest part of the triangle, projected from the break |

### Filters

Propose a plan only if all hold: relative confidence at least 0.05 (an average count’s share of the 20 stored); reward-to-risk to the first target at least 2.0, net of fees and slippage; no more than half of the parent timeframe’s confidence on scenarios that oppose it, unless the plan is labelled counter-trend. All thresholds are settings. One plan per trade: counts that propose nearly the same entry and stop give one plan.

### Stop

Stop = invalidation price plus a buffer on the far side, buffer = max(0.25 × ATR(14) of the entry timeframe, 0.1% of price). Levels come from the analysis series (spot) or from CME, while plans are for the perpetual. Convert every level to the perpetual with the current basis between the two series, and show both prices on the card.

### Size, leverage and liquidation

```latex
q = \frac{E \cdot r}{|P_{entry} - P_{stop}| + c}
```

where E is account equity (entered by each user; read from their Bybit account once the account sync exists), r the risk per trade (default 1%, hard cap 2%), and c the per-unit cost of fees on both sides plus slippage.

1. Notional = q × entry price.
2. Margin budget per trade = 20% of equity by default. Leverage = notional ÷ margin budget, rounded up to the exchange’s step with a minimum of 1×, capped at the max leverage setting (default 10×). If the cap binds, reduce the size and report the lower risk.
3. Approximate isolated-margin liquidation for a linear perpetual: long ≈ entry × (1 − 1/L + MMR), short ≈ entry × (1 + 1/L − MMR), with MMR from the exchange’s tier table. Prefer the exchange’s own figure when its API provides one.
4. Require the distance from entry to liquidation to be at least 2× the distance from entry to stop. If not, lower leverage step by step while the margin stays within budget. If the budget runs out first, shrink the size until both conditions hold and report the lower risk. Plans assume isolated margin.
5. Estimate funding cost at the current rate over the expected holding time: the scenario’s time projection to the first target when it has one, otherwise 3 days.

### Management hints

Suggested, not enforced: take 30–50% at the first target and move the stop to break-even; trail the stop behind lower-degree wave 4 lows (or highs for shorts). A plan expires when its scenario changes state, when price reaches the first target before entry, or after a set number of bars.

### Plan card

Each card shows (order and folds: UI › Interaction): scenario and position, setup type, side, entry, stop with its invalidation reason, targets with their bases, reward-to-risk, size, leverage, liquidation price, risk in USD and % of equity, funding estimate, warnings (open gap near the stop, conflicting timeframe), expiry, and a one-line note that it is analysis, not advice. The user can mark a plan as taken and log fills in their journal.

### Portfolio guard

Warn when the summed risk of all armed plans exceeds 5% of equity.

## UI, alerts and API

The UI is a core feature, not a wrapper: it should feel like a professional trading terminal on a desktop and a calm, glanceable app on a phone. Design comes before code: tokens, components and mockups of every screen at 390 px and 1440 px, in both themes, are done in M0, and screens are built against them. Telegram carries every alert so the app does not need to be open.

### Design principles

1. **Price first.** The chart takes most of the screen; panels slide over it rather than shrink it.
2. **One focus at a time.** One scenario is highlighted and the rest are ghosted, so the chart never turns into a mess of labels.
3. **Every level explains itself.** Hover or tap any line, zone or label to see what it is, why it is there and how far price is from it.
4. **Numbers read at a glance.** Tabular figures, fixed decimals per instrument, and distance in % beside every absolute price.
5. **Calm by default.** Motion only to show change, such as a new count or a filled gap. No decorative animation, no layout jumps on live updates.

### Visual language

- Dark theme by default (deep neutral grey, not pure black), plus a light theme built from the same tokens.
- Inter for interface text with tabular numerals on; JetBrains Mono for prices in tables and price tags. Type scale: 12, 14, 16, 20, 28 px.
- 4 px spacing grid, 8 px corner radius, 1 px hairline borders, no heavy shadows or gradients.
- Colour is semantic only: each colour means one thing and is defined once as a token.

| Token | Used for |
| --- | --- |
| `bull` / `bear` | Candles, long and short plans, direction badges |
| `invalidation` | Invalidation lines, stops, liquidation warnings |
| `target` | Target zones and target price tags |
| `gap-cme` | CME gap zones and their ledger badges |
| `gap-fvg` | FVG zones, quieter than CME gaps |
| `scenario-1` to `scenario-5` | One distinct hue per ranked scenario |
| `warning` | Conflicting timeframes, low confidence, stale data |
| `accent` | Selection, focus, primary actions |

Include a colour-blind palette switch (blue and orange instead of green and red), and never rely on colour alone: direction also shows as an arrow or a word. All text meets WCAG 2.1 AA contrast in both themes.

### Chart design

- **Library.** TradingView Lightweight Charts v5, which supports multiple panes and plugin primitives for custom drawing ([v5 announcement](https://www.tradingview.com/blog/en/tradingview-lightweight-charts-version-5-50837), [pane primitives](https://tradingview.github.io/lightweight-charts/docs/plugins/pane-primitives)). Build gap zones, target zones, wave labels and invalidation lines as series or pane primitives. Show the TradingView attribution through the `attributionLogo` option, as its licence requires.
- **Panes.** Price on top; optional volume, RSI and MACD panes below, resizable, on one shared time axis.
- **Names on the price pane.** No two texts touch. A layer only asks for labels; one label layout places them all and draws them. No name goes under the reading line, and what shows depends only on the state of the chart, not on the order it arrived in (price ticks aside, which move nothing for a few pixels).
  - **Levels** (your entry, stop, take profit and liquidation, plan levels, invalidation, targets, the price now, road map) are named in a column against the right scale, in price order, with a box on the scale for each and a leader line when a name had to move. Room is kept right of the newest candle. Without room the least important go first, in this order of importance: your own levels, the price now, the invalid level, the plan's stop and entry, then targets. Your stop, liquidation, entry, first two take profits and the plan's stop are never left out while the pane can hold them. A warning ("no stop", "old") is never cut: the name gets shorter. A target area is named by its near edge everywhere.
  - **Other names** (wave numbers, gaps, releases, news, the trend filter's strip, swing points) stand at their place. A name covers no candle; a wave number covers no candle body. A narrow strip at the newest candle stays free of names, except wave numbers and the names of counts that end there. The nearest open CME gap above and below the price are named first. One that has no room is shortened, else left out and counted: "+N more labels" opens the list.
  - **Whose a level is** shows in the word (Your, Plan, none), the form (filled, solid outline, dashed outline) and the line.
- **The mark's card.** Resting on a mark for 120 ms, or a tap, shows its name, its warnings, what it is, its value and the way to Help. With a mouse, a click on a plan, a wave count, a gap or a road map opens its details at once. On a phone a tap shows the card first, for every mark, and "Details" opens the details or the whole card in a sheet. Warnings are in the short card too. Marks that share a label share the card.
- **What is on the chart now.** A list of every mark with its level and distance from the price, from the keyboard, from Layers and from "+N more labels". It says which names have no room on the chart. Choosing an entry moves the keyboard into its card; Esc goes back to the entry.
- **Grid.** Only the main chart names its levels; the others show the boxes on the scale and the wave numbers, and say "+N more labels" when one has no room.
- **Wave labels.** Small pill badges at each pivot in the scenario’s colour and degree notation; provisional pivots drawn hollow. Another count is named by its end, “Count 4”, not by a bare digit.
- **Invalidation and targets.** A dashed level named “Invalid below” or “Invalid above”; targets as translucent bands and levels named “Target 1”.
- **Gaps.** CME gaps as bands that extend right until filled, named with date and fill %; filled gaps fade out and are named in their card. FVGs are quieter and hide below a zoom threshold.
- **Price scale.** It shows numbers only: its own and one box for each named level. Whole numbers above 10,000 while there are levels; the exact price is in the card.
- **Crosshair readout.** The reading line, top left: the candle under the pointer (else the newest) with its time and open, high, low, close, change %, volume, and RSI and MACD when their panes are on, each named. Its place is kept free of candles. Under it, while pointing: the pointer's price, how far it is from the price now and from the invalid level; otherwise the nearest gap. Distances in the rows are from the price now; each says whether it is above or below the price.
- **Replay.** A time slider scrubs through scenario snapshots, so a user can watch how a count evolved bar by bar.
- **Multi-timeframe.** Desktop: a 2 × 2 grid of timeframes with a synced crosshair and the selected scenario tree highlighted in all four. Phone: swipe between timeframes.
- **Analytics charts.** Survival curves, calibration plots and backtest R-curves use visx or ECharts, styled with the same tokens.
- **Performance.** Pan and zoom at 60 fps with 50,000 bars loaded; history loads lazily; overlays redraw only when their data changes.
- **Releases.** A vertical mark at each release on 15m to 1d (see Market context), named at its foot; where names would touch the more important one stays and the other keeps a dot. On Bitcoin charts the warnings also name the market readings that are not normal.

### Layout

| Viewport | Layout |
| --- | --- |
| Desktop, 1280 px and up | Left rail: the markets in groups, Market mood and the next release (candle lengths on screens without their own). Centre: chart. Right inspector: the selected scenario, plan or gap. Bottom drawer: gap ledger, plans and news. Copilot in a right-hand drawer. |
| Tablet, 768 to 1279 px | Chart plus one collapsible side panel. |
| Phone, under 768 px | Full-width chart; bottom tab bar (Chart, Wave counts, Plans, Gaps, Copilot); details in draggable bottom sheets; turning to landscape opens a full-screen chart. |

**The chart screen on a tablet and a desktop.** Nothing lies over the chart but the reading line and, under the
shell, the banner about old data (the rows start below it). Above the chart:

- The market row: name, price with its change and what that is over, the state of the price (live, late, stale,
  reconnecting, replay), candle length, Indicators, Layers, “4 charts” and Replay. Older candles loading or failed are
  said here, with “Try again”.
- The counts' row: “Wave counts, ranked”, the five chips (and a chosen one outside them), “A ranking, not a
  probability” and “Whole count”. Loading, failed, none, switched off and a market without counts are said here.
- The chosen count: its sentence, the invalid level and the next target with how far they are, the figure measured
  on past counts where there is one; then every warning in words (in the phone's order, never folded away; a press
  says more) and the notes: a position on another market, the trend filter, the road map.
- A grid chart has its own head (candle length, Main, next move, disagreement, reading); above the four stand the
  market row and the warnings once. A cell under 600 px wide or 280 px high has a short head: date, close, change
  and two levels; the candle's other figures and the pointer's price lie over its chart while it is pointed at, left
  of the labels' column and, in the chart being pointed at, on the half away from the pointer (where the crosshair
  only follows, at the top); names and wave numbers under the box move or fold until it goes. The head's height never
  follows the pointer. Under 450 px of width that box stands only in the chart being pointed at (not in the ones
  whose crosshair follows) and is shorter: the candle's high and low and how far the pointer is from the price, or
  the high and low alone where the plot is very narrow. A quiet chart boxes on its axis only the price and the levels
  its head names.

**Layers.** “Layers N on” in the market row lists what can be drawn: each with a sample, its name, its hint and a
switch (CME gaps, fair value gaps, wave counts, your position, road map, trend filter, releases, news, sudden moves), then the
swing points, the log scale and “What is on the chart now”. A phone has the same list in its Market sheet. What
only Bitcoin has is not offered for other coins. The number counts what can draw on the chart on screen: the four
charts and a replay draw the wave counts and the log scale alone, and say so at the head of the list.

**Open panels.** The inspector, the tablet's side panel and the Copilot slide over the screen; the chart screen is
drawn that much narrower, so that its rows, the price axis and the names stay beside the panel. Where less than
360 px would be left, the panel lies over the chart.

**A small phone.** A price pane under 420 px wide and 240 px high shows at most six labels in the column: the levels
farthest from the price go into “+n more labels” first; your own entry, stop and liquidation, the price and labels with a
warning stay.

These rows read the same figures as the phone's, from one place.

**The phone's chart screen.** Nothing lies over the chart. Above it: the price with what it is of and the main count,
then a row for warnings. Below it: candle lengths, your position, the chosen count's levels, and the counts with
"Details". Your stop, liquidation and amount at risk, the invalid level, and late or old prices are always on the
screen. The price scale keeps at least 60% of its height for the candles; reached targets are not drawn, except
while a whole count is shown. On a market of another coin, the levels row and “Details” say that wave counts are for
Bitcoin only.

- Only a broken price stream or an old feed greys the price; the app's own update channel has the quieter note "Live
  updates are paused". The row shows the worst price trouble, the warnings list every one.
- Amount at risk is the server's figure, the one the plan card shows, with fees and slippage. A missing stop is a
  warning. Old account figures say their age.
- A level counts as passed, and a target as reached, by the last closed candle.
- Nothing done on the chart and no price tick changes its height. With large text the chart keeps 220 px and the
  screen scrolls.
- A low screen with two positions shows one, and RSI and MACD as one line of values.
- Replay shows nothing of the present, in the count's details too. One exception: "Layers" opens the live market
  sheet.
- "Live" is said only while the price stream is live; otherwise the desktop's word stands there. A reconnecting stream
  becomes a warning after 10 s.
- The price row keeps one height: the count stands beside the price from 22.5 text sizes of width, else under it.
  Prices from 10,000 are whole numbers there, as on the chart's scale.

### Interaction

- Command palette (Ctrl or ⌘ + K): jump to an instrument, timeframe, scenario or gap, or ask the copilot.
- Shortcuts: 1 to 5 switch timeframe, \[ and \] cycle wave counts, G toggles gaps, F toggles FVGs.
- Selecting a scenario card highlights it on the chart; selecting a gap or plan row scrolls the chart to it.
- Each plan card has a **risk ruler**: one horizontal scale showing liquidation, stop, entry and targets in true proportion, so a cramped stop or a close liquidation is obvious before reading any number. Its levels are named in full words in two rows that never touch; names are placed for the ruler’s measured width, each at its own mark, with a short tick where that is not plain. Liquidation, stop and entry are always named; a target without room is named under the ruler as not named there.
- The **plan card** reads from the top: side, market, plan number, status and expiry; one box with every warning; the member's own position at Bybit on a taken plan; the ruler; eight named figures (entry, stop, target 1, reward to risk, planned risk, size, liquidation, leverage); then folds (further targets, the same prices on spot, fees and funding, why this entry and stop, all open; how to manage it, closed), the journal, the buttons and the note that it is analysis, not advice. A warning is never inside a fold. Beside the member's own figures ("Your stop"), the plan's say "Plan stop"; converted prices say "≈ Plan stop". An account that is not isolated is named by its mode. A closed, expired or dismissed plan keeps its warnings under "Warnings when the plan was made", without an alarm. Prices are in the quote coin per base coin and the card says so once.
- Live prices flash for 300 ms on change; new events slide into a notification tray instead of popping up.
- Every screen has designed loading (skeletons), empty and error states. A stale-data banner appears when any feed is more than two bars late.
- Installable as a PWA, so it opens from the phone’s home screen.

### Words and hints

One word per thing, in every view and on every screen (#132). `features/help/terms.ts` holds each term's label, its short name for the chart and its unit; `termTexts.ts` holds its hint (at most 140 characters), the longer text, its group, the screens that show it and related terms, and is loaded when the browser is idle or at the first hint. `scoreLabels.ts` holds the plain names of the score's parts.

- **Say** "wave count" and "Main wave count" (not scenario, leading count), "Invalid below" or "Invalid above", "Target 1", "Your entry, stop, take profit, liquidation" for the Bybit position, "≈ Plan entry, stop, target 1", "Fair value gap", "Layers", "Market mood" (the sentence "Context, not a signal" stays), "Expected swings", candle lengths "15m, 1h, 4h, 1 day, 1 week" on buttons, reward to risk as "2.0 to 1", "2.0 times the risk", "Details" and "Lists" for the panels, "Share of the ranking", "214 cases". Screens take these up one by one. Code names, API fields and URLs keep their names.
- **Never:** guaranteed, safe, will, signal (but "not a signal" and the MACD's signal line), opportunity, smart, powerful, easy money, probability (but "not a probability" and the measured figure). A test holds this and the hint length.
- **A number never stands alone:** it has a visible name (`Fact`), and a unit where it has one. A hint is an extra, never the only name, and never the only place of a warning or a button.
- **`Hint`** is a label with a ?; its card has the name, the hint, the value now and "More in Help", which opens the help panel at that word. Mouse: opens after 300 ms, closes 150 ms after the pointer left label and card, a click pins it. Keyboard: Enter or Space opens and moves into the card, Esc gives the focus back, focus alone does not open. Touch: a tap, a bottom sheet on phones and the card elsewhere, on a 44 px target (a pane that holds hints is padded 16 px or more). One card is open at a time, and pressing a ? never presses what holds it.
- **`Fold`** is a title with its main value; one press opens it, and the choice stays until the app is reloaded; a warning stays in sight when it is closed. **`IconButton`** shows its name and key on hover and keyboard focus, not on touch.
- **Screen readers:** the ? is named "What is …?"; "≈" and arrows are read as words.
- **Help panel** (`features/help`, loaded when first opened): a sheet at the right, the full width on a phone. Opened by the Help button in the header (desktop, tablet), "Help" beside News in the phone's Market sheet, the key `?`, the palette ("Help", "Help: Liquidation") and "More in Help" in any hint. It has a search over names, hints, longer texts and the old and traders' words ("Inv", "FVG", "R:R", "T1", "expectancy", "win rate", "drawdown"; a hyphen, slash, colon and space count as the same, a plural "s" may be there or not, and where nothing matches one wrong letter is allowed in longer names); the words of the screen that is open; what the app does and does not do; the chart in five lines; every word by group; and the keys (not on a phone), listed from the keys the app listens to (a test presses each). One word shows its hint, longer text, an example with made-up numbers where it helps, related words, "Show me" (goes to its screen and says what to expect there; not for patterns only an admin can switch on) and "Ask the copilot about this", which only fills the question in (on desktop not while another window is open over the screen). Esc gives the focus back. On a phone the panel has its own history entry, so back closes it and stays on the screen; a closed panel never stays on that entry (after a reload or "forward" the app steps back off it). Screens do not take that entry, "back" or "forward" for a new link. A form with unsaved values stays as it is underneath, and "Show me" asks before leaving it. The term "View" is left out until there are Simple and Pro views.

### Wave counts in plain words

`features/scenarios/plain.ts` turns a count into words, for the list and the details, and for the rows above the chart once they are built. It says what the app reads and where that is wrong, never what price is going to do.

| Count | Phrase |
| --- | --- |
| Impulse or diagonal, wave 1, 3 or 5 | “Going up, wave 3 of 5” (or down) |
| The same, wave 2 or 4 | “Going down, pause in wave 4 of 5” |
| Zigzag or flat | “Correction down, wave C of A, B, C” |
| Triangle | “Sideways triangle, wave D of A to E” |
| Combination | “Sideways correction, second part” |
| Finished | “Move up finished” (with “its correction still running” while the app follows it) or “Correction finished” |

- **The sentence** is “The app reads this as going up, wave 3 of 5; it is wrong if price trades below …” (or “if a candle closes below …”, as the count's trigger says; “at or below” where touching is enough, as in the engine). A level at or below zero is said to be missing, and an invalidated or superseded count is one the app no longer reads so.
- **The last close** is the newest candle that is not flagged as a spike. It is polled every minute and refreshed by a wave count event. Only a close at or after the count's `as_of` can pass a level (“The app checks the count again at its next analysis”) or a target (“Already passed”).
- **An ended count** says at the top when, why and at which level it ended, is “Not ranked any more”, and shows what proved it wrong only when it was invalidated.
- **The rule** is written as people speak (“Wave (5) may not go below the end of wave (4)”), a target of another candle length as “On 1 day candles: …”.
- **The side** of the invalid level follows the engine: against the count's direction, except for a finished pattern and for waves C and E of a triangle.
- **The share** of a count is a ranking, not a probability; that is written once per list and in every count's details, and never folded away. The score is written “0.66 of 1”, a measured figure with what it counted and its cases (“43% reached target 1 (214 cases)”).

### Showing a whole wave count

A count can begin thousands of bars back, while the chart opens at about 165. “Show on chart” on a count, and
“Whole count” by the count picker (in “Details” on a phone, where it closes the sheet), show all of it. What the view
says about itself, with its buttons, is a line over the chart, and on a phone a row beside it, above the chart:

- from a little before its first point to the newest bar, with room on the right for the targets and, where that is
  not enough (a phone), for the whole price-label column. It is fitted again when that column changes, until the
  user moves the chart. A short count keeps the usual zoom;
- older bars are loaded first when needed (1,000, then 5,000 a page), and one line says so. A failed page is asked
  for again only by “Try again”; loading stops once the loaded bars alone overfill the screen; leaving the chart
  ends the request;
- the wave layer is turned on, a replay ends, the 2 × 2 grid gives way to one chart and the phone's sheet closes.
  A move by the user while older bars load cancels it. Picking another count in the picker does not move the view;
- bars may get narrower than usual for this view (0.03 px instead of 0.5). A screen too narrow even then shows the
  newest part and says so;
- when the highest price in the count's range is over five times the lowest and the log scale is off, the view uses
  the log scale, says so and offers the normal one, which switches off the user's own log scale too;
- the line says “The whole count” only while that count is drawn and in view. Otherwise it names what is shown and
  offers “Whole count”. With the volume pane off the candles keep above it;
- “Back to the newest bars” restores the former zoom with the newest bar left of the price labels, puts the focus on
  the chart, and does not carry that zoom to another market.

Every wave of the shown count is named, on a phone too. Its names are placed before all other names in the pane,
in more places around the turn (with a short line when moved), on candles if nothing else is free, and in place of
price labels other than one's own levels and the price, which then count in “+N more labels”. The count's details
list every wave with its end price and time.

### Frontend stack

React with TypeScript and Vite; Tailwind CSS with shadcn/ui on Radix primitives; Motion (formerly Framer Motion) for transitions; TanStack Query for server state; Zustand for UI state; cmdk for the command palette; supabase-js for sign-in and Realtime; deployed on Vercel; Storybook for every component.

### UX quality bar

- The owner approves a mockup of each screen before it is built.
- Every component has Storybook stories in both themes, with visual regression tests (Playwright screenshots).
- Lighthouse mobile performance score of 90 or more for the app shell; first chart render under 2 seconds on 4G.
- Fully keyboard-navigable; each chart has a text summary for screen readers.

### Screens

1. **Chart.** Candles with every overlay described under Chart design, each one toggleable. Instrument, timeframe and scenario pickers; the top five scenarios with confidence bars.
2. **Wave counts** (at `/scenarios`). One card per count of a candle length: its name and place, its plain sentence, the invalid level, targets 1 and 2 and its share of the ranking; all stored counts, the five on the chart first. The details give the sentence, the levels, the place in the ranking, what would prove it wrong, and folds for all targets, why this score, the larger and smaller waves and how the count changed. An Explain button opens the copilot on that count.
3. **Gaps.** Two tabs: "Open gaps" and "How often they fill".
   - Desktop and tablet show a table: market by its plain name, kind of gap, date, "Fills at, CME", "Fills at, spot", "Away from price", status, "Filled so far" and "Open for" ("Appeared" when filled gaps are listed too). Where the table has less room it loses the time and the fill bar and lets words wrap; with less still, and on phones, there is one card per gap ("S&P 500 gap, 18 Dec"), each figure under its name, with "above" or "below" next to the distance; the card with a spot price names the CME price in its sentence. The fair value gap table heads the kind column "Candle length". A gap whose fill is not computed yet is not called open: "Appeared 30 days ago".
   - The CME price and the spot price are always named as such. "Away from price" is measured on the gap's own market; the line above the list says so, with the time of each market's price and how late it arrives, once for markets that share both. "Furthest away" in the details is a distance from the gap's edge, with its unit.
   - The statistics tab shows the survival curve and, for each time, the share filled with the number of cases; on phones one card per group instead of the table. The seed list check is a table on desktops and cards below that width.
   - The filters fold under "Filter" on phones (open in Pro); the closed line names every filter that is not at its default.
4. **Trade plans.** Cards as specified above, filterable by status, with journal entry.
5. **Settings.** The user's own settings (risk, plan filters, fees, alerts, display), account equity, followed markets, alert rules and Telegram link. An admin also sees, under "Admin only", the shared analysis settings, the watched markets and Members (invite, reset sign-in, remove). After v1, also the user's Bybit connection: status, key checks, expiry and equity source. Every field has a plain label, a sentence on what it does and its unit where it has one. On phones the parts of the analysis settings are a list, not a row of tabs. A member who follows no market is told so at the top of the alert settings and in the notification tray (above its events, when there are some), with a button to the followed markets: they get no new trade plans, and no Telegram alerts about wave counts, gaps or the trend filter (other alerts, such as their Bybit account, releases or sudden moves of Bitcoin, still arrive).
6. **Bybit account** (after v1). Equity and wallet, margin mode, open positions, fee rates and recent fills, each with its age. The position's figures carry a name with a hint (your entry, mark price, your liquidation, leverage, margin, unrealised result). Shown in the navigation while an account is connected.
7. **Copilot.** Chat drawer available on every screen. A new chat offers four questions. A cited item keeps the number the answer uses, with what it is: "CME gap 12 Dec (4512)", "Fair value gap 17 Dec, 4h (881)", "Count 1d #123, now ranked 4" or "Count 1d #123, ended", "Plan 17"; until that is known, or when it cannot be found, by its number alone.
8. **News** (after v1). Headlines, newest first, filtered by topic and source; also a tab of the bottom drawer. Context, not a signal (see News). The top of the list says that "Received" is when the app got a headline.

The **watch list** has three groups: Bitcoin, Ether, and other markets (the S&P 500 first). Bitcoin goes by its symbol. Every other market goes by a name that says which one it is, everywhere it is named (watch list, header, command palette, Settings, alerts): "Ether, spot (Binance)", "Ether, perpetual (Bybit)", "Ether futures (CME)", "S&P 500 futures", with the symbol below where there is room and, for late data, "Data arrives about 8 h late". A watched market whose feed has never delivered a bar is not listed (all are while none has one). Settings list no single contract months.

**What only Bitcoin has** (wave counts, trade plans, fair value gaps, the market mood readings, the trend filter) is not offered on another coin's or the index's market: its switches are left out, and where a panel would stay empty or load, a sentence says these are for Bitcoin only.

The notification tray names the market of every feed, plan, gap and count event so that spot, perpetual and CME can be told apart ("BTCUSDT · Bybit perp"), says "wave count", says "Prices are not arriving" for a stale feed, and says under an event what to do next where there is something to do. The bell's tooltip says what its number counts.

### Alerts (Telegram)

| Event | Default |
| --- | --- |
| New trade plan passing filters | On |
| Price enters a plan’s entry zone | On |
| Wave count invalidated, with the new top count | On for the top 2 per timeframe |
| Target zone reached | On |
| CME gap partially or fully filled | On |
| New primary gap formed (weekend, holiday or Saturday window) | On, above minimum size |
| Price within 1% of an open BTC primary gap | On; re-arms only after price moves 2% away |
| Worker heartbeat missed for 10 minutes, or a feed stale for more than two bars | Always on; ignores quiet hours |

After v1, the Bybit account sync adds position and key alerts (see Bybit account sync), and road maps add their own (see Road maps), as does the trend filter (see Trend filter); the release heads-up is off by default (see Market context), as are the news alerts per topic (see News) and the messages about sudden moves (see Sudden price moves). Deduplicate identical alerts within 30 minutes, per user. Each alert links to the relevant screen. Alerts go to each user's own Telegram chat: plan, entry-zone and (after v1) position alerts only to the plan's or account's user; scenario, target and gap alerts to every user who follows the instrument. Alert rules, quiet hours and the time zone are per user. The heartbeat alert goes to admins.

The worker pings an external dead-man’s-switch service (for example Healthchecks.io) every minute. If the pings stop, that service sends the heartbeat alert to Telegram, so a crashed worker cannot silence its own warning.

### API

REST behind Supabase Auth. Each user signs in with email, password and TOTP; sign-ups are disabled; the API verifies the Supabase token, accepts only members (see Users and access) and limits every personal read and write to the signed-in user. Live events reach the web app through Supabase Realtime on the event table, and live prices come straight from the exchange’s public WebSocket.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/instruments` | Watched instruments |
| GET | `/candles` | OHLCV by instrument, timeframe, range |
| GET | `/pivots` | Swing pivots by instrument, timeframe and sensitivity, with confirmation times |
| GET | `/gaps` | Gaps by id, instrument, kind, status |
| GET | `/gaps/stats` | Fill statistics with sample sizes |
| GET | `/gaps/reconciliation` | Seed list vs computed gaps |
| GET | `/scenarios` | Scenarios by instrument, timeframe, status |
| GET | `/scenarios/{id}` | One scenario with snapshot history and tree |
| GET | `/analysis/summary` | All timeframes for one instrument, consolidated (copilot’s main input) |
| GET | `/plans` | Trade plans by status |
| POST | `/plans/{id}/dismiss` | Dismiss a plan |
| POST | `/plans/{id}/journal` | Log taken, fill, exit, notes |
| POST | `/sizing` | Deterministic size, leverage and liquidation for given inputs |
| POST | `/copilot/chat` | Copilot conversation turn |
| POST | `/backtests` | Start a backtest run |
| GET | `/backtests/{id}` | Backtest report |
| GET, PUT | `/settings` | Read and change the signed-in user's own settings |
| GET, PUT | `/analysis-settings` | Read the shared analysis settings; change them (admin) |
| GET | `/settings/defaults`, `/analysis-settings/defaults` | The code's default settings, for showing and resetting a field |
| GET, PUT | `/watchlist` | The signed-in user's followed instruments (among the watched ones) |
| GET, POST | `/road-maps` | The signed-in user's road maps with their state; write down a new one |
| GET, PUT, DELETE | `/road-maps/{id}` | Read one; edit it (with the revision it was read at) or remove it |
| PUT | `/road-maps/{id}/stage` | Mark a stage done, step back or follow again: names the stage to be active |
| GET | `/road-maps/{id}/agreement` | The engine's shown counts against the active stage |
| GET | `/zone-measure` | The stored levels inside a price zone, the same for every member |
| GET | `/trend-filter` | The trend filter's current state and settings, the same for every member |
| GET | `/trend-filter/history` | Its history as runs of equal score and size limit |
| GET | `/news` | Stored headlines, one entry per feed item, by topic and source, with each source's state and the fast source's (`all_sources`, `posts`) |
| GET | `/news/marks` | Headlines that get a chart mark on `tf` (15m, 1h, 4h, 1d), with the time they are complete from |
| GET | `/releases` | US releases around now, the warning window and whether each event's dates may be out of date |
| GET | `/market-context` | The long/short ratio and the volatility index: newest value, its word, and 30 days of history |
| GET | `/market-cap` | The total crypto market cap by period (`tf` 15m to 1w, `start`, `end`, `limit`, `source`): last (with its time), lowest and highest sample, their number, shares; since when, source and its link, last read, state, and up to when it shows if the newest samples are left out |
| GET | `/price-moves` | Sudden price moves, newest first (`limit`, `before`; `since` and `until`), each with the headlines published around that time and whether Tree News was connected |
| GET | `/admin/instruments` | Every instrument with whether it is watched (admin) |
| PUT | `/admin/instruments/{key}` | Watch or unwatch an instrument (admin) |
| GET | `/me` | The signed-in member: role, and whether the one-time password is still to be replaced |
| POST | `/me/password-changed` | Called by the web app once the user has chosen their own password |
| GET, POST | `/admin/users` | List members; invite one with a one-time password (admin) |
| POST | `/admin/users/{id}/reset` | New one-time password, every session signed out and TOTP removed, for a locked-out trader (admin) |
| DELETE | `/admin/users/{id}` | Remove a trader and all of their personal data (admin) |
| Realtime | `event table` | Shared scenario, gap, health and trend filter events, and the user's own plan, alert and road map events, pushed to the web app |

## Users and access

Swellchart serves a small invite-only group: the owner and the traders they invite. It is not a SaaS: there is no public sign-up, no billing and no organisation model. The design goal is that two traders can use it side by side without seeing or affecting each other's trading.

### Roles

- **Admin.** The owner is the first admin. An admin does everything a trader does, and also manages members, the watched instruments, the shared analysis settings and calibration runs that change them.
- **Trader.** Uses the shared analysis and manages only their own data.

Roles are stored in `private.app_user`, which is also the list of members: a Supabase user without a row there is refused by the API and by Realtime.

### Invitations and first sign-in

- Supabase sign-ups stay disabled, and no email is sent (Supabase's built-in email only reaches the project's team). An admin creates each account, in Settings → Members or from a terminal with `swellchart-admin invite`. The API creates the Supabase user with a random one-time password and shows it to the admin once; the admin passes it on privately.
- At first sign-in the user enters their email and the one-time password, enrolls an authenticator app (TOTP), then chooses their own password (at least 12 characters). Until they have, the API answers only `/me` and `POST /me/password-changed`, and Realtime sends them nothing. The API does not take the web app's word for it: it keeps a digest of the one-time password's stored hash and unlocks the account only once the hash in Supabase Auth differs. That means a new password, because Supabase refuses to set the same password again.
- The API and Realtime accept an access token only while its Supabase session still exists, so a reset or a sign-out takes effect at once, not when the token expires.
- A member who loses their password or authenticator asks an admin for a reset: a new one-time password, every session signed out, every TOTP factor removed, and their data kept.
- An admin can remove a member. Removing deletes the account and, by cascade, every personal row it owns.
- Through the API an admin can reset or remove traders only, never themselves or another admin. Admins are reset or removed with `swellchart-admin`, which needs the production environment; that is also how a locked-out admin recovers.

### Shared and personal data

| Shared: one copy for everyone | Personal: one user's, nobody else sees it |
| --- | --- |
| Instruments and which are watched (admin), candles, sessions, gaps and their statistics, pivots, scenarios and their history, news headlines, the US release calendar, the market readings, the analysis settings (admin, including the copilot's daily message cap), backtest calibration, trend filter history | Settings for risk, plan filters, fees, alerts (with the daily brief) and display; account equity; followed instruments; trade plans; journal; road maps; alerts and the Telegram link; copilot conversations and the count against the daily cap; backtest runs; after v1, the Bybit key and everything synced from the account |

Personal settings and shared settings are separate models (`UserSettings` and `AnalysisSettings`) with no key in common, so a user's change can never alter the analysis another user sees.

### Isolation

- Every personal table has a `user_id` that is not null and cascades on delete. It references `private.app_user`, except in `journal`, whose foreign key is `(trade_plan_id, user_id)` into `trade_plan`: an entry can only point at the same user's plan, and it goes when the plan or the user goes.
- In the API, every query on a personal table takes the signed-in user's id as a required argument. There is no variant that reads all users, except the worker's per-user loops.
- Browsers read only the `event` table, through Realtime: shared events (no `user_id`) and their own, as a member with a TOTP-verified session who has replaced the one-time password. Personal tables are not granted to browser roles at all; their row-level security policies allow only the user's own rows, as a second line of defence.
- No screen or endpoint shows an admin another user's personal data. Two limits are stated plainly to invited users: the owner operates the database and its backups, so can technically see everything; and an admin who resets a trader's sign-in receives a password that would let them sign in as that trader. A reset is never silent, though: it signs the trader out and their own password stops working.
- The web app clears its cached API data whenever the signed-in user changes, so a shared browser never shows the previous user's data.
- Tests: for every personal endpoint, a second user gets 404 for the first user's ids and never sees their rows in a list; Realtime delivers a personal event only to its user; removing a user deletes all their rows.

### Engine, alerts and copilot

- The pipeline runs every shared step once (candles, gaps, swings, waves, targets). Then, for each user who follows the instrument, it runs the planner with that user's settings and sends that user's alerts.
- One Telegram bot serves everyone (`TELEGRAM_BOT_TOKEN`). Each user links their own chat from Settings: the app shows a one-time code, the user sends `/start <code>` to the bot, and the worker stores the chat id with that user. Alerts go only to linked chats.
- The copilot reads the shared analysis plus the asking user's own plans, settings and (after v1) account. Conversations are stored per user. The daily message cap (100 by default) is one shared setting, counted per user.
- After v1, each user connects their own Bybit account (see Bybit account sync).

## AI copilot

The copilot is a Claude model (model name in settings) that answers questions about the analysis by calling the app’s own API as tools; it never computes or invents levels itself.

### Tools exposed to the model

- `get_analysis_summary(instrument)`
- `get_scenario(id)` and `list_scenarios(instrument, timeframe)`
- `list_gaps(instrument, status)` and `get_gap_stats(instrument, kind)`
- `get_trade_plan(id)` and `list_plans(status)`, limited to the asking user's plans
- `get_candles(instrument, timeframe, range)`, downsampled to at most 300 bars
- `compute_sizing(entry, stop, equity, risk_pct, leverage_cap)`, which calls `/sizing`
- After the Bybit account sync: `get_account_summary()`, which calls `GET /account` and `GET /positions`

### Behaviour rules (system prompt)

- Every price, ratio or percentage in an answer must come from a tool result in the same turn. Cite the scenario or gap id beside it.
- Always present the leading count, at least one alternative, and the invalidation level of each.
- Say “relative likelihood” for uncalibrated confidence, never “probability”.
- No promises of outcomes. Plans are analysis for each user’s own decisions.

### Number check

After generation, extract every price, ratio and percentage from the answer (not dates, times, timeframes such as 4h, or wave labels) and confirm it matches a tool-result value (allowing for rounding). If any fails, regenerate once with the failing numbers named; if it fails again, strip them and add a note.

### Typical questions

- “Why is the bullish daily count ranked first?”
- “What happens to the counts if BTC trades below a given price?”
- “Summarise all timeframes in five lines.”
- “Which open CME gaps sit inside a target zone?”

### Optional daily brief

A scheduled job sends each user who switched it on a short Telegram summary at their chosen time: top count per timeframe, changes since yesterday, their plans armed, gaps filled, the US releases due in the next 24 hours, and the headlines since the last brief (see News). Cache summaries per bar close to keep model costs low.

## Backtesting, calibration and testing

The backtester replays history bar by bar with no look-ahead, so a user can see how often each kind of count and plan actually worked before trusting it. A run belongs to the user who started it and uses their risk settings with the shared analysis settings; only an admin applies calibration results to the shared settings.

### Walk-forward replay

- Use the same rule as live: at each bar close extend the last leg and check invalidation, and rerun the incremental search only when a new pivot is confirmed. Use only data and pivots confirmed by that time. Split the range into yearly chunks, each with a one-year warm-up, and run them in parallel. Target: a full replay of one instrument from 2018 in under 6 hours on 4 vCPU.
- Simulate every plan on later 1m data: entry fills when touched; when the stop and a target fall in the same 1m bar, assume the stop hit first.
- Include fees, slippage and funding with the same settings as live.

### Metrics

Per setup type and per confidence bucket: number of plans per month, share won (of the closed trades, those that reached target 1 before the stop), average result (per closed trade), result per plan, average win (trades that reached target 1) and average loss (trades that hit the stop), worst drop, time in trade. Per scenario: share invalidated, share reaching the first target before invalidation.

On screen every figure carries its name in plain words (share won, result per plan, average result, worst drop). Results are shown in times the risk ("× risk") and a rate always has its number of cases ("214 cases", "few" below 30). The report says what would have happened in the past with these rules and after which costs, never what will happen. Four figures stand in view (plans made, share won, average result, worst drop); the rest are under "All figures".

### Calibration and weight tuning

- Plot relative confidence against the realised rate of reaching the first target before invalidation. Fit isotonic regression per timeframe only where at least 100 plans exist; otherwise pool timeframes and say so. Once fitted, the UI may show calibrated probabilities with their sample size.
- Tune guideline weights on a training period and judge them only on later data: train 2018–2022, validate 2023–2024, test 2025 to date.

### Tests

- **Unit.** For every hard rule, hand-built pivot sequences that must pass and must fail.
- **Property-based** (Hypothesis): no emitted scenario breaks a hard rule; a long plan’s stop is always below its entry; risk never exceeds the configured cap; liquidation is always beyond the stop by the safety multiple.
- **Synthetic waves.** A generator builds price paths from known wave structures with adjustable noise. At low noise the true count must rank in the top 3 in at least 70% of runs.
- **Golden cases.** The owner hand-labels 5 to 10 historical BTC stretches; regression tests require the owner’s count in the top 5.
- **No look-ahead.** Results computed as of time T must not change when the run is repeated with more data after T.
- **Gap module.** The seed reconciliation report, plus a manual spot-check of 10 random computed gaps against TradingView’s BTC1! chart.
- **Copilot.** 20 scripted questions with zero unsupported numbers.
- **Isolation.** With two users, every personal endpoint, Realtime event and copilot tool returns only the caller's data, and removing a user deletes all of theirs (see Users and access).

### Definition of done for v1

- [ ] BTC CME gap ledger computed from Dec 2017 to date, with a reconciliation report where every seed level is matched within 0.5% or explained.
- [ ] Maintenance-window gaps and ES, NQ, GC, CL gaps detected daily without errors.
- [ ] FVGs on 1h, 4h and 1d for the BTC perpetual.
- [ ] At least one valid scenario per timeframe (1w, 1d, 4h, 1h) for BTC, each with invalidation and targets; a full refresh finishes in under 10 seconds on the Railway worker (4 vCPU).
- [ ] Zero hard-rule violations in the property tests.
- [ ] Trade cards with sizing and liquidation check; Telegram alerts working end to end.
- [ ] Backtest report for 2018 to date with a calibration curve.
- [ ] Copilot passes the 20 scripted questions.
- [ ] Two users, the owner and an invited trader, operate independently: each has their own settings, plans, journal, alerts and Telegram chat over the same shared analysis, and the isolation tests pass.

* [ ] Every screen matches its approved mockup in both themes at 390 px and 1440 px and meets the UX quality bar.

- [ ] Running on Vercel, Railway and Supabase, with TOTP sign-in, the heartbeat alert and the 1m Parquet archive in place.

## Bybit account sync (after v1)

After v1, each user can connect their own Bybit account with a read-only API key. The owner connects their main account (a unified trading account in isolated margin mode). Each account is synced, checked and alerted on separately, and only its user sees it. Plans are then sized on real equity, the journal fills itself from executions, and open positions show on the chart. The app still never places, changes or cancels orders, and never changes leverage, margin mode or transfers funds.

### Key and permissions

- Each user creates a Bybit V5 API key with read-only access and binds it to the worker's fixed outgoing address, which Settings shows. IP binding is required, because a key may read someone's main account: the worker refuses a key that `query-api` reports with no bound IP. This needs a fixed address: a Railway plan with static outbound IPs, or a relay, a server with a fixed IPv4 address to which the worker opens an SSH tunnel that leads only to Bybit. TLS runs from the worker to Bybit, so the relay sees no key. When the tunnel is down the sync waits; it never uses another way.
- The user pastes the key and secret into Settings. The API seals them with the worker's public key (a libsodium sealed box) and stores only the sealed value in `exchange_account`; only the worker holds the private key (`BYBIT_KEY_SEAL_PRIVATE_KEY`). Neither the API nor the web app can read a key back, an admin included; they read synced data from Postgres. A user replaces their key by pasting a new one, and removes it by disconnecting.
- On start and at every 5-minute reconciliation, the worker calls `GET /v5/user/query-api` ([Bybit docs](https://bybit-exchange.github.io/docs/v5/user/apikey-info)), because a key's permissions can be edited on Bybit at any time. It accepts the key only if `readOnly` is 1, `type` is 1 (a personal key, not one linked to a third-party app) and `permissions.Wallet` has no `Withdraw`. Otherwise it stops that account's sync, discards the key from memory and sends that user an always-on alert.
- Bybit expires keys without a bound IP after 90 days, and 7 days after a password change ([Bybit docs](https://bybit-exchange.github.io/docs/v5/user/create-subuid-apikey)); an IP-bound key does not expire this way. The worker still reads `expiredAt`: when it is present, it alerts 14 days before it and again 2 days before.
- The same checks confirm the account itself: `GET /v5/account/info` must report `unifiedMarginStatus` 3 to 6, a unified trading account ([Bybit enums](https://bybit-exchange.github.io/docs/v5/enum)). Every endpoint and field here assumes one, so a classic account (1) stops the sync with an alert.
- The account client is a wrapper that hides the `ccxt` exchange object and signs only requests whose path is on an allowlist of read endpoints (the table below plus `query-api`). A test checks that every other path is refused before signing, so no order, leverage, margin-mode or transfer call can be made through it.
- Never log request headers, signatures or the key; keep `ccxt` verbose mode off for the account client.

### What it reads

| Data | Bybit V5 source | Used for |
| --- | --- | --- |
| Wallet balance and equity (unified account) | `GET /v5/account/wallet-balance`, private `wallet` stream | Equity for sizing, portfolio guard |
| Open positions | `GET /v5/position/list`, private `position` stream | Chart lines, plan warnings, portfolio guard |
| Executions | `GET /v5/execution/list`, private `execution` stream | Journal fills |
| Open orders, including conditional stops and partial TP/SL | `GET /v5/order/realtime`, private `order` stream | Finding a position's stop when it is not set on the position itself |
| Account type and margin mode | `GET /v5/account/info` (`unifiedMarginStatus`, `marginMode`) | Checking that it is a unified account in isolated margin mode, which plans assume |
| Fee tier | `GET /v5/account/fee-rate` | Fees per side in sizing and backtests |
| Risk limit tiers | `GET /v5/market/risk-limit` (public, already read in M1) | Maintenance margin rate for liquidation |

Private streams drive live updates; a REST reconciliation every 5 minutes catches anything a stream missed. Calls go through `ccxt` like the market data.

In isolated margin mode, Bybit's account-wide wallet fields do not apply, except `totalEquity`. Equity comes from `totalEquity`; available balance and margin in use come per coin from `walletBalance`, `totalPositionIM` and `totalOrderIM`.

### How the app uses it

- **Scope.** The main account can hold positions and fills that have nothing to do with Swellchart: other symbols, spot or options holdings, manual or bot trades. The sync reads linear perpetual (`category=linear`) positions, open orders and executions for every symbol; spot and options holdings count only through equity. Plan warnings, journal matching and the stop alert cover positions on a plan's instrument. Other positions appear on the account screen and count in the portfolio guard, because their risk is real; their stop alert is a setting, off by default.
- **Equity.** Each user's setting `equity_source` chooses where E in the sizing formula comes from: their manual figure, or their account's total equity in USD. Because this is the main account, its equity can include holdings not meant for trading, so Settings shows the Bybit figure beside the manual one, the source in use and the last sync time.
- **Fees.** Fee per side follows the account's fee tier instead of the default.
- **Journal.** Executions on a plan's instrument are proposed as matches: an opening fill on the plan's side between the plan's creation and its expiry marks it taken, with its fill price; closing fills until that position is flat give the exit price, however long that takes. The user confirms or edits each match. Manual entry stays available.
- **Positions.** The chart draws an open position's entry, its stop and take-profit (set on the position or as open conditional orders), and its liquidation price when Bybit reports one. Bybit leaves `liqPrice` empty in some cases, gives only an estimate for cross margin and none in portfolio margin mode, so every use of it must handle a missing value. The plan card warns when the live position has no stop, when its stop differs from the plan's, or when its size risks more than the plan. Plans assume isolated margin, which the owner uses; each user's account is checked on its own. If `marginMode` is anything other than `ISOLATED_MARGIN` (`REGULAR_MARGIN` is cross, `PORTFOLIO_MARGIN` is portfolio margin), every plan card and the account screen show a warning, and liquidation comparisons are skipped until the mode is isolated again.
- **Portfolio guard.** Summed risk includes open positions, measured to their stop; without a stop, to the liquidation price; without either, the whole position margin counts as risk. A position with `autoAddMargin` on can lose more than its margin, because Bybit tops it up from the balance: without a stop, it counts as unlimited risk and the guard warns. Plans assume auto-add margin is off, and the plan card warns when it is on.
- **Alerts.** On by default: the account leaving isolated margin mode, a position on a plan's instrument without a stop, a position within 5% of its liquidation price (when Bybit reports one), the sync failing for 15 minutes, and the key's permission or expiry warnings.
- **Stale sync.** When the sync fails, a stale-data banner appears, sizing keeps the last known equity with a warning, and position alerts pause until it recovers.

### Storage and API

| Table | Key columns |
| --- | --- |
| `exchange_account` | id, user\_id (one account per user in v1), venue, label, sealed\_key, account\_type, margin\_mode, read\_only, ip\_bound, key\_expires\_at, last\_sync\_at, status |
| `account_snapshot` | account\_id, ts, equity\_usd, coins (jsonb: per coin wallet balance, position and order initial margin) |
| `position` | account\_id, instrument\_id, ts, side, qty, entry\_price, liq\_price, stop, take\_profit, auto\_add\_margin, unrealised\_pnl |
| `execution` | account\_id, exec\_id (unique), instrument\_id, ts, side, qty, price, fee, order\_id, trade\_plan\_id |

The other tables reach their user through `account_id`, and every read is limited to the signed-in user's account. `execution.trade_plan_id` is the only link between fills and plans, and may only point at the same user's plan; the journal reads its fills through it. New endpoints: `PUT /account/key` (seal and store a key) and `DELETE /account` (disconnect), and the reads `GET /account` (equity, margin mode, sync status, key checks), `GET /positions`, `GET /executions` and `GET /matches` (proposed and confirmed journal matches); `POST /matches` confirms or changes a journal match for the fills it names. The `event` table gains an `account` type for position, fill and sync changes, so the chart and plan cards update live. The copilot's `get_account_summary()` tool calls `GET /account` and `GET /positions`.

## Road maps (after v1)

A road map is a user's own big-picture scenario on one instrument: up to 12 stages that alternate up and down, each with a price zone (the far end may be open), optional dates, a note and optional levels that cancel the map. It is not a trade signal, and the wave engine does not read it.

- **State** comes from closed 1m bars, spikes left out, in a worker job every minute. A stage is reached when price touches the near edge of its zone. It is done when a minute closes the map's reversal (10% by default) back from the extreme and outside the zone; for an open-ended zone the reversal is enough.
- **Cancelled** when price passes a cancel level: a typed one, else the previous stage's far edge (or the extreme really reached, when that is further). The first stage has no default. In one bar, cancel wins. Dates never change the state.
- **Exactly once:** the state, the last bar looked at and the `road_map` events are written in one transaction.
- **By hand** the user can mark a stage done, step back and follow a cancelled map again.
- **On the chart** the map is drawn on its own market on 4h, 1d and 1w (not in the grid or replay); other charts of the coin link to it. A "Whole map" view fits every zone, and the price scale can be switched to logarithmic.
- **Alerts:** the user is told on Telegram when a stage's zone is reached, when a stage is done (the last one: the whole map) and when the map is cancelled. One switch for the three, held in quiet hours, one alert per transition (a unique index). Changes made by hand are not sent.
- **Limits:** 20 road maps a user.
- **On screen:** stages are named ("Stage 1: down to …"), and the engine's view of the active stage is called "What the app's counts say", open by default. A count is shown with its rank and its share of the ranking in words.
- **Against the engine:** next to the active stage, per timeframe, the shown counts whose next move is the stage's direction with a nearest target in its zone (not reached yet, or reached with price still in it), with their relative likelihood (and calibrated figure), and the leading count when it does not agree. A sum of relative likelihoods is never a probability of the road map. The plan instrument is read through the BTC wave series.
- **Measuring a zone:** the stored levels inside a typed price zone, each with its source: target zones of the shown counts (not reached, or holding the price), open primary CME gaps (spot equivalent off the CME instrument) and retracements of the last four confirmed legs of the 1w and 1d swings. With none, it says so and names the nearest on each side. Both only read; they create no plan.

## Trend filter (after v1)

One size limit for the long side of Bitcoin, from 0 to 100% of the account without leverage, worked out once a day from Bitstamp BTC/USD daily closes. It is risk control: it changes no count, plan, size, likelihood or backtest, and says nothing about shorts.

- **Trend score:** the latest close against the closes 20, 40, 80 and 160 daily candles earlier. +1 for each it is above, -1 for each it is below, none for an equal one; the sum divided by 4, or 0 if it is not positive.
- **Volatility scale:** the sample standard deviation of the last 30 daily log returns times √365. The scale is 0.30 divided by that, at most 1; 0 when price has not moved at all.
- **Size limit:** score times scale. The published value changes only to or from 0, or when the two differ by more than 0.05.
- **Completed candles only:** the candle that opens on day D counts from D + 1 day, 00:00 UTC. The first result needs 161 candles.
- **Job:** the worker reads the missing Bitstamp daily candles from 00:01:30 UTC, tries again every 5 minutes, and computes the whole history again when a candle or a setting changed. The first history comes from `swellchart-data backfill`.
- **Shown** by the chart header of Bitcoin charts and on the Plans screen; out of date when the newest close is more than a day and two hours old.
- **Strip:** under the daily and weekly Bitcoin chart, three heights (flat, half, full score), switched off in the Layers menu. A daily bar shows what was known when it opened, a weekly bar what was in force at its last day.
- **On long plans:** one line on a proposed, armed or taken plan when the filter is flat for the day it was made, and on proposed and armed plans today's size limit next to the plan's share of the equity (not when out of date). The plan, its size and its likelihood are unchanged.
- **Past values** are as computed now, not as shown then: a changed setting or a corrected candle rewrites them.
- **Alerts:** one Telegram alert, at most one a day, when the published limit changes, to the followers of the BTC wave series or the plan instrument. One switch, held in quiet hours.

## News (after v1)

Headlines on crypto and US macro, stored with the minute they reached the app. **Context, never a signal:** they change no count, plan, likelihood or backtest, and get no good or bad label.

- **Sources:** free feeds only, offered for this kind of reading (see Sources). Sources and rules are code. Never article text, scraping or paid sources. Social media stays excluded except for one feed, Tree News, by the owner's decision and with its operator's agreement. A site that refuses is left alone.
- **Tree News** (source `tree`): context, never a signal, like every headline. Its rows are read only by what names it: `/news` gives them when `source=tree` or `all_sources=true` is asked for, `/price-moves` puts them beside a move, and the topic alerts take them for a member who switched on `news_tree`. A list without a source filter, the chart marks, the daily brief, the export and everybody else's topic alerts hold the seven other sources; the copilot reads no headlines.
- **Tree News, the connection:** one websocket in the worker (`wss://news.treeofalpha.com/ws`), off unless `TREE_NEWS_ENABLED`; a free key, if set, is sent as a login and never logged. A ping every 20 s, closed after 45 s without an answer; connected again after 1 s, doubling to 5 min. Refused (at the handshake, or within 30 s of the login and before any item; a later close is an ordinary disconnect): once again after 1 min, then after 1 h, doubling to 24 h, and shown as not allowed. Nothing for 60 min: connected again once; connected for 3 h without an item: silent. Items wait in a queue of at most 500 and are stored in groups, at most once a second; on SIGTERM what waits is stored first. After a break of more than 60 s, a restart included, Tree's list of recent items is asked once, after 3 min: kept is what lies in the break or 2 min before it, at most its last day, never as `live`; one time limit of 30 s for the whole request, and a list that cannot be saved is asked again. The server's answer to an accepted login names the user; none of it is stored or logged.
- **Tree News, what is shown:** posts of a fixed list of accounts on X and Truth Social, exchange notices, government pages and articles of any outlet, each only when the word lists give a subject, not counting the writer's own name. Replies, reposts and later parts of a thread are held back. A post's first paragraph is its title, without links at its end. Where the quoted text comes apart from the title, the account's own words are shown, with "Quotes a post by @x" as the summary. Otherwise text from a likely sign of a quote is cut off, and a post marked as a quote with no sign to cut at, or whose title names another account, is held back. Tree's own origin `Terminal`, `Bloomberg`, `Binance EN` and `usGov` is taken at its word, also without a link, and named as what it is. Any other notice or government page needs an https link on a listed host, and any other article an https link; it is named after that link's site, on Tree's own pages after the outlet Tree names. An outlet's name in front of its headline is left out. Explanations ("How to …", "What is a …") and pages that members write (Binance Square) are not shown. A notice or government page of a site the app reads itself is held back. Items are for signed-in members only and are not exported. The same text within 24 h is shown once, and so is what Tree marks as a repeat of a shown item (or of one already shown as its repeat; the latter is kept in memory and lost on a restart). Held back items are stored for 30 days, then deleted whole, except those beside a price move, which are kept; images, coin suggestions and the text of articles are not kept.
- **Tree News, times and links:** `live` only when it came over the connection, the connection was heard within 30 s before, and Tree's time is at most 2 min before or 5 s after arrival, and for a post its own time too. A post's time is read from its number; other items have no publisher's time. Links to posts are built by the app; others are kept only when https and on a listed host, without tracking parameters.
- **The list's answer:** each headline says its `kind` (post, article, notice, government page; a feed's by its source), for a post the account's `handle`, and `official` when that is a listed official body's account and the link is on X. `posts` (`all`, `without`, `only`) is applied before paging; `continues_with_post` says that the first headline after the page is a post, so that a run of posts folded at the end of a page may go on. `fast_news` is the state of Tree News and since when: connected (since the connection began), lost (last heard), silent (the last item, or the connection's start), not allowed (last heard, if ever), not in use (the worker runs without it, which it writes down when it starts) and never connected. A time more than 5 minutes ahead of now is not believed: the connection counts as lost. After a deliberate stop of the worker it can read as connected for up to 3 minutes more: nothing is written on stopping, because a new worker that is already connected could be written over as lost.
- **Sudden moves' range:** `since` and `until` (with a time zone, both included, `since` before `until`) take the moves that ended then. At most 100 an answer; `more` says that older ones of the range are left out, and `before` asks for them.
- **Unknown source:** a row of a source that the running version does not know is skipped, so that a release can be taken back.
- **Reading:** a worker job every minute asks the feeds that are due (5 to 30 minutes), with conditional requests, a size and time limit and no redirects. One source that fails or changes its format does not stop the others.
- **Input is untrusted:** XML with a document type or entity is refused; titles and summaries become plain text of at most 300 characters; a commercial site's description over 600 is dropped; links must be http(s) on the source's own site.
- **Times:** `published_at` as the feed gives it, empty unless certain and with its zone; `received_at` set once and never changed; `seen_after`, the read before. A row is `live` only when the source was read within the last three intervals (not a first read, not after an outage) and, for a first version with a time, when that time is less than an hour before that read.
- **Versions:** an edited title is a new row beside the first, at most 20. One item of one source is one entry. The same news from several sources is not grouped, on purpose: there is little to group and a wrong join does harm. It can be added later, computed from what is stored.
- **Labels:** what it is about (Bitcoin, Ether, crypto, US macro; none: stored, not shown) and a topic (hack or outage, ETF, regulation, macro, exchange, other), from word lists on the title.
- **Health:** a source that was not read for an hour (or three intervals), or has had nothing new for longer than its usual pause, is reported as such.
- **Export:** `swellchart-data news export` writes every stored version of the seven feeds with all its times, and nothing of Tree News; `news relabel` recomputes labels only, in batches, and leaves Tree News rows alone.

- **In the app:** `/news` and a tab of the desktop drawer, asked again every minute, with all eight sources. Each entry: the title, when it was received (or published or first read, with "Not received live"), who says it (the outlet; "Post by @handle", "Notice from …", "Article on …", "Government page · …" for Tree News), "Official account" where it is, the topic, "Details" (published, received, edits) and a link that opens in a new tab. A post longer than 200 characters shows its start, with "Show all". Filters by topic, by source and by posts (all, without, only); an empty result names the filters that are on and offers to take them off. Feed text is shown as text only.
  - **Runs of posts:** of three or more posts in a row the newest stands and the rest are one line with their number, times and accounts, which opens them. Never folded: a post of an official body, a post on hacks and outages (where a missed line can cost money), and nothing under "Posts only". Folding runs over all loaded pages together; a run at the end that goes on reads "At least …". An opened line stays open as new posts and older pages arrive, and a row the reader has opened is not folded away.
  - **State of the sources:** the feeds that are silent or cannot be read; and the fast source when it is connected, lost, silent or not allowed; lost and silent say since when. Nothing when it is not in use or was never connected (an empty list of fast news alone says which), and no "connected" from an answer that could not be refreshed.

- **Marks on the chart:** on the single live chart, 15m to 1d (none on 1w), switched with "News" in the Layers menu. A mark is one item of one source, placed at the time its marking version was received (a closed market: the next bar): the first version that is relevant and on an important topic (hack or outage, ETF, regulation, US macro), which must have been received live. So it is never before the app could know of it, and a later edit does not move or remove it; the title is the latest one, the topic the marking version's, and the card says when a newer edit was seen. 15m shows every source for 14 days, 1h every source, 4h and 1d official sources only (media write about these topics every day and every bar would be full); at most the newest 500. Marks closer than 28 px share one glyph with their count, at the newest one's bar. They sit at the bottom of the price pane, one row above the release names, in neutral colours. The chart says where the marks begin, so that an earlier stretch does not read as quiet. A click or tap opens the headlines (8, then the News screen); a button does the same for the marks in view with the keyboard; a screen reader gets a summary line.

- **Alerts from Tree News** (`news_tree`, off by default): the same topics, rule and hourly limit; a post reads `Post by @handle: "…"`. The switch is "Fast news in news alerts" with the other news alerts.
- **Alerts:** a Telegram message per headline on the topics a member switched on (hacks and outages, ETFs, regulation, US macro, exchanges; all off by default), at most `news_per_hour` (4) in an hour, official sources first. What counts, and from when, is the marks' rule; exchange news follows the same rule on its own topic. An edit is sent only when received less than an hour after the article was published. Queued within 10 minutes of receipt or not at all, and dropped when not sent within 10 minutes; none in quiet hours, once per item. One article can arrive from its own site and from Tree News: a headline with the same title (compared as beside a move) or the same link (without tracking parameters) as one the member was told in the last 24 hours, or as one queued with it, is skipped. Nothing in a headline becomes tappable in Telegram: no address, @name, hashtag, cashtag or bot command. It links to `/news`.
- **In the daily brief:** at most 5 headlines on important topics from the last brief's due time to this one's (at most 7 days, 24 hours without a last one), official sources first, then by topic and the newest. Left out first when the message is too long (after the openings and changes). Never part of what the model reads.

## Market context (after v1)

What surrounds the market, shown beside the analysis and never part of it: context, not a signal. No count, plan, likelihood, size or back-test reads it.

**Crowd positioning and implied volatility.** Hourly, by a worker job, from public endpoints without a key.

- **Long/short ratio:** accounts long for each account short on the BTCUSDT perpetual, from Binance (default) or Bybit, one shared setting. It counts accounts, not money. The two are never mixed in one series, and the app never changes the source by itself.
- **Volatility:** Deribit's BTC volatility index, the close of each finished hour.
- **Readings** against the 30 days up to the newest value: the ratio is "crowded long" or "crowded short" from 1.5 standard deviations off their mean, else "normal"; the index is "calm" at or below 0.85 and "tense" at or above 1.15 of their mean, else "normal". Shared settings. No word with fewer than 480 of the 720 hours, or a newest value over 3 hours old, which the app works out again while it is open. No value from after now is read.
- **Failures** keep what is stored and are shown on the card: refused, unreachable or changed. An answer without an hour of the asked range counts as changed; a request has 30 seconds in all.
- **Shown** on the "Market mood" card, each reading with its name and unit ("long per short", "% a year") and a line captioned "last 30 days, dashed: average", what they count behind an info button, and on the chip of Bitcoin charts when not "Normal". No alert, and no bull or bear colour.
- **Kept** without an end date, about 17,500 rows a year. A value read again keeps the time it was first stored.

**US release calendar:** Federal Reserve statements, CPI and the jobs report.

- **Source.** The official schedule pages only, in New York time, stored as UTC. The worker reads each weekly; a refused page is asked again after a week, another failure after a day, and a failure changes nothing stored. When a site refuses, its page can be saved in a browser and loaded with `swellchart-data releases load`.
- **Changes.** A page read replaces the future dates of the years it lists; past releases stay. A page that is not fully understood, or would remove at least two more coming dates than it adds, in total or in any one year, stores nothing (a saved page: unless loaded with `--allow-removals`).
- **May be out of date** when an event was never read, has no future date, or was last read longer ago than the shared setting allows; dates from a saved page, when they reach less than 45 days ahead or were loaded over 200 days ago. The card says so, and so does the chart's chip.
- **Warning window**, shared, 2 hours before to 1 hour after: "moves are larger than usual around releases". It is shown on open plans and added to alerts about the market or an open position.
- **Shown** in the "Market mood" card of the market panel, the time with its zone, a warning above the chart when a release is within a day, and marks on the chart (15m to 1d; switched per browser; left out when zoomed so far out that they would crowd).
- **Heads-up alert:** per user, off by default, 60 minutes before, once per release, not sent during quiet hours.
- **Daily brief:** the releases due in the next 24 hours.

## Sudden price moves (after v1)

A sharp move of Bitcoin, stored with the headlines published around that time. **Close in time is not cause,** and nothing here says why the price moved. Context, never a signal: no count, plan, likelihood, size or back-test reads it.

- **Markets:** `BTCUSDT@bybit-perp`, confirmed by `BTCUSDT@binance-spot`, named in the code; another watched market never starts a move.
- **A move:** from the lowest (rise) or highest (fall) price in the window to the last close, at least 1.2% within 5 minutes or 2.0% within 15, and at least 6 times the usual for that hour. Spot must have moved at least half as far the same way. Minutes flagged as spikes are left out. Both markets need the newest minute.
- **Usual:** the median of the same measure over the last 28 days, for that hour and the hours beside it, weekdays and weekends (UTC) apart, from the minutes before the hour. With fewer than 14 days of minutes nothing is detected.
- **Pause:** for 60 minutes after a move, a new one only when it is a move by the rule above and either the price has gone further the same way by twice the last threshold, or it goes the other way by at least twice its own. After that, only once the price has been calm (no window at its threshold) at some time since the last move.
- **Stored** is the state when the move was found: its end, last price and size. The price may have gone on.
- **Job:** at seconds 12, 32 and 52, over closed one-minute candles; only the newest minute, and only when it closed less than 3 minutes ago, so nothing is reported about old moves after an outage. It works without Tree News.
- **Headlines:** published by their source, or placed in the news list, from 10 minutes before the move started until 10 minutes after it was found: everything the list shows, from every source, and posts of official bodies, headline desks and `realDonaldTrump` held back only because no word matched. Looked for again for an hour, as a feed is read some minutes late. Each is given as it read when the move was found (one that came later: as first stored), with its published and listed times, and when a newer version arrived.
- **In the answer** the same title (without case, punctuation, links and lead words such as "BREAKING") stands once, the earliest, with the number of the others; nothing is joined on shared words. At most 30 a move, those published nearest its start, with the number left out.
- **Tree News connected:** connected when the move was found, without a break from the start of the headlines' time; nothing is said when it is not in use or was never connected. It does not mean nothing is missing.
- **Kept** without an end date. A held back Tree item beside a move is not deleted after 30 days; `news tree-forget` removes the items from the moves too, and their text from stored alerts and their events (a waiting news alert is dropped); what Telegram delivered stays in the chats.
- **In the app:** the "Sudden moves" tab of `/news` (`?tab=moves`), with the number found today beside its name. Newest first, by day in the browser's time zone, older ones with "Show more"; asked again every minute. A move is one line that opens to the change, the usual size, the price and its market, from and to, the headlines, what the message says about them and about fast news, and "Show on chart" (the market on 15m, scrolled to the move with its card open; older candles are loaded on the way). `?move=<id>` opens that move, or says that it is no longer here. The state of fast news stands above the list as over the headlines, and a move without a headline says in its line when fast news was not connected the whole time or is not in use.
- **On the chart:** a mark where each move ended, on the single live chart of a Bitcoin market, 15m to 1d (none on 1w and none in replay), switched with "Sudden moves" in the Layers menu, on by default. "↓ 1.8% in 5 min", or "3 sudden moves" for marks closer than 96 px, on the candle that holds the move's last minute, with a thin line to it that runs through at most one other candle. The marks are labels of the chart's own layout: they cover no candle and no other name, and those without room are counted with "+n more labels", as are all of them on a small phone's pane that already folds level labels. The chart asks `/price-moves` for the span it shows, at most the newest 100. A click or tap opens a card beside the mark (a sheet on a phone) with what the News screen shows of the move; a group lists its moves. A button does the same for the marks in view with the keyboard, and a screen reader gets a summary line, also when the moves cannot be loaded. No move: nothing at all.
- **Telegram message** (`price_move`, off by default): to each member who switched it on, whether or not they follow a market. First direction, size and time in one line ("Bitcoin fell 1.8% in 5 minutes (14:02 to 14:07 UTC), to 86,400."), in the member's time zone; then the usual size for the hour (below 0.05 %: "less than 0.1%"), at most three headlines (those published nearest the start of the move) or "No headline found so far.", a line when fast news was not connected the whole time or is not in use, that close in time does not prove the cause, and the line on a release that is close. A headline is cut, escaped and nothing in it becomes tappable. It links to the move in the app (`/news?move=<id>`); older messages link to the chart of the market, and those links still work.
- **Limits, fixed:** none in the member's quiet hours (dropped, not sent later); at most one an hour, and once more for a move at least twice as large as the last one told; at most five a UTC day, the fifth saying until when, in the member's time, no more follow; one per move; only while the move is less than 10 minutes old, else dropped. A message that was never delivered does not count. A move held back by the hourly limit can still be told within its 10 minutes.

## Total crypto market cap (after v1)

The total value of all crypto, kept to look at. Never a signal: no alert, count, plan, likelihood, size, back-test, brief or copilot tool reads it.

- **Sources.** CoinMarketCap, the address its web site draws its chart from: no key, not a documented API, so it can change or stop any day, which is why the values are stored. It is the series shown. CoinLore's public totals are collected beside it as a spare. The client name says nothing about who runs the app, and a refusal is never worked around. **The sources' terms are checked before the app is opened to others.**
- **Samples, not trades; a line, not candles.** A sample is the total and Bitcoin's and ether's shares at one moment. CoinMarketCap's have their own times and go back to 2017-08-17; CoinLore's carry the time of reading. A share the source does not give is null, never 0.
- **Live.** One request a source every five minutes, never two at once and no catching up of missed runs. CoinMarketCap is asked for the last hour; what is missing is stored and what the source changed within that hour is taken over, nothing older; after a longer break, up to seven days at once. Switched by the shared setting `context.market_cap_enabled` (on).
- **History.** `swellchart-data market-cap backfill`, by hand, week by week, one request every three seconds, resumable, safe beside the worker; `market-cap status` shows what is stored and missing per year.
- **Checks.** A total outside 0.02 to 50 trillion USD, or a share not between 0 and 100 %, is not stored. A row of an answer that cannot be read is skipped and counted; the answer counts as changed only when no row can be read.
  - **CoinMarketCap, one rule for the live job and the history:** left out are a single sample more than 10 % from the last kept one and from the next while those agree within 10 %, and a run of up to six samples all more than 50 % from both sides while the sides agree. At the newest end a sample that moved more than 10 % waits, and up to six that moved more than 50 %. With nothing kept before, samples count from the first one the next two agree with. A real move lasting one sample is lost; a wrong value lasting longer than the rules say is kept. The loader prints every jump over 10 % it keeps.
  - **CoinLore, one reading at a time:** a move of more than 10 % from the last stored total, and the very first reading, are held until three readings in a row each agree with the one before within 10 %; the same number again does not count, and a held reading is dropped after 30 minutes without another.
  - A source that stops changing is stored as it says, with each sample's time.
- **Periods** 15m, 1h, 4h, 1d and 1w, rounded as candles (weeks from Monday 00:00 UTC): the last sample, the lowest and highest, and how many. A period without a sample is left out, never filled.
- **State:** ok, waiting (nothing yet), not updating since a time (refused, unreachable, changed, absurd, unchanged: its own samples have shown one number for over an hour; held: a move waits; behind: it answers with nothing new; or the worker silent), off, or unavailable (the tables are not there yet).
- **One source a series.** Two sources are never joined: their totals differ by several percent.
- **Faulty samples are left out when the line is read,** old and new; they stay stored. A sample is left out when its total is more than 5 % off the median of the samples within 1 h before and after it while Bitcoin's own part (total × share) and ether's own part are each within 2 % of their medians; a sample without ether's share is never left out. The server judges the history once in the background (the line is unjudged until then), keeps the result, judges the newest hours at each request and everything again once a day; a failed judging keeps the old result and is tried again. When the newest samples are left out, the answer says so (`state` `newest_left_out`, `shown_until`).
- **Screen** (`/market-cap`, from the watch list row "Total crypto market cap" and the command palette): a line of its own for periods of 15m to 1w, the total or without Bitcoin (total × (1 − Bitcoin's share)), the newest 1,000 periods, with round grid lines, dates, and the value read by pointing at the line or with the slider. A period's value is its last sample, whose time is said, and a running period is marked. Since when samples are kept, "not traded prices", that faulty samples are left out, the source with its link, "not updating since …" and "could not refresh" when so. All times in UTC. A period without a sample breaks the line. No change figures and nothing that reads like a forecast.

## Milestones

Build in this order. Each milestone ends with a demo to the owner and its tests passing; do not start the wave engine (M4) until data, gaps and swings (M1–M3) are solid.

1. **M0 Foundation.** Repo swellchart; Vercel project (web); Railway services (api, worker); Supabase project (Auth with TOTP, Storage bucket); Docker Compose plus the Supabase CLI for local development; CI with lint and tests; settings model (shared and personal), database schema and migrations, members and roles with invitations by one-time password, design system (tokens, type, components in Storybook) and owner-approved mockups of every screen.
2. **M1 Data.** `ccxt` backfill and live feeds for BTC spot and perpetual; Bitstamp daily history; Databento 1m backfill from 2017-12-01 for BTC, ES, NQ, GC, CL with the contract roll table; data-quality checks; 1m Parquet archive in Supabase Storage; resampling; cost log.
3. **M2 Gaps.** Session profiles, session gap detection, fill tracking, basis adjustment, maintenance-window gaps, FVGs, Kaplan–Meier stats, seed reconciliation, gap ledger screen.
4. **M3 Chart and swings.** Chart screen with candles, gaps, FVGs and pivots; multi-sensitivity ZigZag with confirmation times.
5. **M4 Wave engine v1.** Impulse, zigzag and flat on one timeframe; hard rules, guideline scores, search, scenario snapshots and lifecycle; overlays on the chart.
6. **M5 Wave engine v2.** Diagonals, triangles, combinations; multi-timeframe nesting; degree notation; target clusters and confluence.
7. **M6 Plans and alerts.** Trade planner run per user, plan cards, journal, Telegram alerts with per-user chat linking, Members in Settings.
8. **M7 Backtester.** Walk-forward replay, metrics, calibration, weight tuning, report screen.
9. **M8 Copilot.** Tools, system prompt, number check, daily brief; conversations and the daily cap per user.

After v1:

10. **M9 Bybit account sync.** Per-user sealed keys, read-only key check, equity, positions, executions and fee tier; journal matching; positions on the chart and plan cards; account alerts.

## Config defaults and open questions

Use these defaults until they are changed in Settings. *Personal* settings are each user's own; *shared* ones apply to everyone and only an admin changes them. Values marked *calibrate* should be revisited after the first backtest.

| Setting | Scope | Default | Note |
| --- | --- | --- | --- |
| Risk per trade | Personal | 1% of equity | Hard cap 2% |
| Max leverage | Personal | 10× |  |
| Liquidation safety multiple | Personal | 2.0 × stop distance |  |
| Margin budget per trade | Personal | 20% of equity |  |
| Stop buffer | Personal | max(0.25 × ATR(14), 0.1%) |  |
| Min reward-to-risk to first target | Personal | 2.0 |  |
| Min relative confidence for a plan | Personal | 0.05 | *calibrate* |
| Max opposing confidence on the parent timeframe | Personal | 0.5 of its total | *calibrate* |
| Fees per side / slippage | Personal | 0.05% / 0.02% | Set to the user’s exchange tier |
| ZigZag ATR multiples | Shared | 1.5, 2.5, 4, 6 |  |
| ZigZag percent levels (1d, 1w) | Shared | 5, 10, 20, 35% |  |
| Beam width / stored / shown | Shared | 200 / 20 / 5 per timeframe |  |
| Move on after a retrace of | Shared | 0 (off) | #104; candidates 0.236 and 0.382, chosen by replay |
| Fibonacci σ | Shared | 0.05 | *calibrate* |
| Target cluster width | Shared | max(0.5%, 0.5 × ATR) |  |
| Min CME weekend or holiday gap | Shared | 0.2% of price | *calibrate* against the seed list |
| Min maintenance-window gap | Shared | 0.15% of price | *calibrate* |
| Min FVG height | Shared | 0.25 × ATR(14) |  |
| Invalidation trigger | Shared | Trade through | Option: close beyond |
| Price scale | Shared | Log for Primary degree and above on 1d/1w; linear below |  |
| Timeframes | Shared | 1w, 1d, 4h, 1h, 15m |  |
| Wave-analysis series for BTC | Shared | Binance BTCUSDT spot; on 1d and 1w, Bitstamp before Binance's first bar and in place of that partial one (Aug 2017) |  |
| Plan instrument | Shared | Bybit BTCUSDT perpetual |  |
| Equity source | Personal | Manual | Option from M9: Bybit account equity |
| Gap markets | Shared | CME BTC, ES, NQ, GC, CL, ETH | SOL later |
| Alert dedupe window | Personal | 30 minutes |  |
| Confidence temperature T | Shared | 0.1 | *calibrate* |
| Flat: minimum wave B retracement | Shared | 90% | Option: 61.8% |
| Margin mode | Personal | Isolated |  |
| Default holding time for funding | Personal | 3 days | Used when the scenario has no time projection |
| Gap-proximity alert | Personal | 1%, re-arm at 2% | BTC primary gaps only |
| Release warning window | Shared | 2 h before, 1 h after | Starting values, not measured |
| Release calendar may be out of date | Shared | Last read over 45 days ago | A saved page: under 45 days ahead, or loaded over 200 days ago |
| Release heads-up alert | Personal | Off; 60 minutes before | 5 minutes to 24 hours |
| Long/short ratio source | Shared | Binance | Or Bybit; never mixed |
| Crowded from | Shared | 1.5 standard deviations of the 30-day mean | Starting value, not measured |
| Volatility calm / tense | Shared | ≤ 0.85 / ≥ 1.15 of the 30-day mean | Starting values, not measured |
| Copilot messages per user per day | Shared | 100 |  |
| Alert time zone / quiet hours | Personal | UTC / off |  |
| Trend filter base look-back | Shared | 20 days | Doubled three times: 20, 40, 80, 160 |
| Trend filter volatility window | Shared | 30 days |  |
| Trend filter target volatility | Shared | 30% a year |  |
| Trend filter change band | Shared | 5 points |  |
| Trend filter alert | Personal | On |  |
| 1m bars kept in Postgres | Shared | 90 days | Older 1m history lives in Parquet |
| News sources and their rules | Shared | Seven feeds, read every 5 to 30 minutes | Code, not settings |
| News alerts per topic | Personal | Off; at most 4 an hour | 1 to 20 an hour |
| Tree News in the news alerts; sudden move messages | Personal | Off; off | The limits of the move messages are fixed |
| View: Simple or Pro | Personal | Not chosen | #132. Without a choice the web app decides, from how long the member has had an account. In Settings once the two views exist |
| First-visit hints seen | Personal | None | #132. Written by the app, no field in Settings; known keys only, each once |

### Open questions for the owner

- [x] Which exchange will trades be placed on? Bybit (decided December 2026). It sets fees, leverage steps and margin tiers, and its account is synced read-only after v1.
- [x] Bybit account for M9: the owner's main account, in isolated margin mode (decided December 2026). The sync checks that it is a unified trading account.
- [x] Users: the owner plus invited traders, starting with a trader friend who tests it; analysis shared, trading data per user (decided December 2026, see Users and access).
- [ ] Budget for Databento: run the cost estimate for the 1m backfill since 2017 before buying.
- [ ] Platform plans: Supabase Pro is needed for the data volume; confirm the Railway and Vercel tiers for a 4 vCPU worker, and, for M9, a fixed address for the Bybit key (decided December 2026: a relay).
- [ ] Account equity figure to size plans against (each user sets their own).
- [ ] Five to ten hand-labelled BTC wave counts for the golden tests.
- [ ] Exact gap convention used for the seed list (close-to-open on which bars), so the reconciliation compares like with like.

## Sources

- [CME Group: 24/7 cryptocurrency futures and options launch (1 June 2026)](https://www.cmegroup.com/media-room/press-releases/2026/6/01/cme_group_announceslaunchof247cryptocurrencyfuturesandoptionstra.html)
- [CME Group: cryptocurrency futures and options expansion to 24/7, client overview](https://www.cmegroup.com/markets/cryptocurrencies/files/client-facing-cryptocurrency-futures-and-options-expansion-to-24-7-trading.pdf)
- [Bybit V5 API: API key information](https://bybit-exchange.github.io/docs/v5/user/apikey-info)
- [Bybit V5 API: key expiry without IP binding](https://bybit-exchange.github.io/docs/v5/user/create-subuid-apikey)
- [Databento: CME Globex MDP 3.0 dataset](https://databento.com/docs/venues-and-datasets/glbx-mdp3.md)
- [Databento: futures data](https://databento.com/futures)
- [Supabase: TimescaleDB deprecated on Postgres 17](https://supabase.com/docs/guides/database/extensions/timescaledb)
- [Supabase: migrate to pg\_partman](https://supabase.com/docs/guides/database/migrating-to-pg-partman)
- [Supabase: pricing](https://supabase.com/docs/pricing)
- [TradingView: Lightweight Charts v5](https://www.tradingview.com/blog/en/tradingview-lightweight-charts-version-5-50837)
