# Chart overlays

An overlay is a React component that is a **child of the chart** and draws on it: gaps and pivots
(#18), scenarios (#21), the 2×2 grid's per-chart layers (#24), plan levels (#27). The chart owns the
Lightweight Charts instance (`ChartController`); overlays reach it through `useChart()` and never
create their own chart or touch its series options.

## Two layers

- **Series primitives** (`ISeriesPrimitive` on the candle series) draw things tied to price and
  time: bands, lines, markers, labels on the price scale. Coordinates come from the series
  (`priceToCoordinate`) and the time scale.
- **Pane primitives** (`IPanePrimitive`) draw across a whole pane: titles, watermarks, pane-wide
  guides.

Primitives are plain classes with no React in them. A React wrapper attaches one with
`useSeriesPrimitive(primitive)` or `usePanePrimitive(paneIndex, primitive)` (create the instance once
with `useMemo`), which also detaches it on unmount and passes colour changes to its optional
`applyColors(colors)`.

## Adding an overlay (the steps)

1. Write the primitive class (see `ZonePrimitive.ts`): `attached`, `detached`, `updateAllViews`,
   `paneViews` (a layer draws no text of its own: see Labels).
2. Take colours only from `ChartColors` (`colors.tone('target', 0.12)`), never hard-coded, so both
   themes and the colour-blind palette work. Add a tone to `types.ts` and `colors.ts` only for a
   new token.
3. Write the React wrapper (see `ZoneOverlay.tsx`): `useSeriesPrimitive(useMemo(() => new X(), []))`,
   then push data to it in an effect.
4. Register what the chart's DOM needs:
   - `useReadoutSlot('invalidation' | 'target' | 'gap', (ref) => ({ price, label? }) | null)`: the
     readout shows the level and its signed distance from `ref` (the crosshair's price, else the
     current price). Providers are kept per caller (slot and owner), so a CME-gap overlay and an FVG
     overlay can both fill `'gap'`: the readout shows the nearest level, and unmounting one removes
     only its own provider.
   - `useLevels(owner, levels)` and `useSpots(owner, spots)`: every name on the price pane (Labels below).
   - `useMarks(owner, source)`: what its marks are, for the card under the pointer and the list "What is on the
     chart now". A mark is known by its hit id.
   - `useSummaryLine(key, text)`: a sentence for the screen-reader summary.
5. Pass the component as `overlays` to `ChartView`, or render it inside `PriceChart`.
6. Add it to a story (`WithOverlays` in `ChartView.stories.tsx`) in both themes.

## Labels

`labels/` places every text of the price pane so that no two touch: `types.ts` (what a layer asks for), `layout.ts`
(pure functions: no DOM, no chart), `LabelLayer.ts` (one primitive that draws the result, `controller.labels`).
No layer calls `fillText` itself (pane titles aside).

- `useLevels(owner, levels)`: a price with a name, in a column against the axis, with a box on the axis. 20 px high and
  3 px apart, always in price order, pushed apart around their mean, with a leader line when moved. Lower `rank` is
  more important; without room the highest ranks go first, `keep` labels last (then 16 px high). Outside the pane own
  and `keep` levels stack at the edge with ↑ or ↓, count and plan levels only within 35% of the price. Equal
  formatted prices share one label, one's own name first. The column is never wider than 45% of the pane: names that
  do not fit become the first one and "+2" (`membersOf` lists them all). With `line` the layer draws the level's line
  and ends it before any name.
- **`group` and `fold`.** Give every level of a position its `group` (the position's id): levels of different groups
  are never merged or folded, so with two positions `text` and `short` must name the side. `fold: true` lets close
  levels of one group and name become "…, 2 orders": only take profits set it (ranks 1 to 3 are never folded).
- `useSpots(owner, spots)`: a text at a point. By rank, each takes the first of its `places` that is in the pane and
  3 px from everything, else tries `short`, else is dropped. A text on a plate covers no candle from high to low
  (grid, bands and lines are fine); a wave pill covers no candle body, wicks are fine. `mergeKey` joins labels whose
  first places are within 20 px.
- **`must`.** A name that has to be read (the main waves of a count shown whole): placed before all other spots, on
  candles if nothing else is free, and in place of column labels other than own levels and the price (`columnBlocks`),
  which are then counted as dropped. Never over another label.
- **Owner names are per component.** A second call with the same name replaces the first one's labels, and whichever
  unmounts removes both.
- **Spots.** `places` and `leader` are called again when the view changed, so they read the chart's coordinates each
  time. No place at all (`[]`) means off the pane, which is not counted as dropped. `shortOver` lets a short form that
  is a mark, not a name, lie over candles.
- **Quiet** (`setQuiet`, the grid's side charts): axis boxes and wave numbers only.
- **A low pane.** Under about 80 px the two stops and two liquidations of two positions cannot all stay (16 px each):
  the least important are dropped and counted. The library has no least height for one pane, so none is set.
- `controller.labels`: `setReserved(owner, boxes)` keeps boxes of the price pane free (own levels win over them when
  they would be dropped otherwise; the library's logo is always kept free). `droppedLabels`, `dropped` and `subscribe`
  say what had no room; `moreBox` is the room kept for a "+N more labels" button, whether or not anything was dropped.
  `hitTest(x, y, owner, finger)` gives that layer's member of the label under the point (a finger's reach is the
  fourth argument here, not the third), `membersOf(id)` all of a merged label.
- **The newest candle.** Call `controller.goToNewest()`, not the library's `scrollToRealTime()`, which does not know
  the room the labels keep on the right. That room moves the view only when it rests there.
- While there are level labels the axis has a least width (78 px, 62 on phones; more for long numbers) that only
  grows, its numbers within 19 px of a box are blank, prices above 10,000 are whole (also on the crosshair's axis
  label), the last-price box is off, the library's price line is off while a "Price now" level draws one, and
  `rightOffsetPixels` makes room for the column. All of it is undone with the last label. Scrolled back, each group of
  labels has a plate behind it.
- **A tick** that moves a level without covering or freeing a number of the axis does not redraw the whole chart.
  A few px of slack keep labels from folding, unfolding or changing sides back and forth.

## Rules

- **Redraw only on change.** A data setter (`setZones`) compares its input and calls
  `requestUpdate()` only when it changed. Do coordinate maths in `updateAllViews()`, which the chart
  calls on every pan and zoom, and keep `draw()` cheap: no allocation in the loop.
- **z-order:** zones at `'bottom'`, lines at `'normal'`, labels and titles at `'top'`.
- **Hover:** return `{ externalId, zOrder, cursorStyle, hitTestPriority }` from `hitTest(x, y)`; hover arrives in
  `param.hoveredInfo.objectId` on the crosshair callbacks. Priority 1 is a line or a label, 0 a band.
- **Taps:** the library passes `hitTest` two arguments. With a third one, the reach in px, return the nearest shape within
  it and its `distance` (0 when the point is on the shape); labels and pills must be `zOrder: 'top'`.
- **Return the same array** from `paneViews()` and `priceAxisViews()` until something changes;
  Lightweight Charts caches by reference.
- **Types:** the app cannot import `fancy-canvas` (pnpm's strict layout). Type a renderer's target
  as `Parameters<IPrimitivePaneRenderer['draw']>[0]`. Series primitives are typed with
  `SeriesAttachedParameter<Time, SeriesType>`.
- **No canvas in jsdom.** Test the pure parts (selection, merging, maths) in vitest; check drawing in
  Storybook and the screenshot tests.

## Several charts (#24)

Each `PriceChart` makes its own `ChartController` and its own store, registries and label layer, so
several charts can sit side by side (the 2 × 2 grid in `features/mtf`). One chart's crosshair drives
the others like this: `controller.subscribeUserCursor(listener)` reports only crosshair moves the
user made (pointer or keyboard, not those from `followCursor` or a data update), at most one per
frame, and `null` when the pointer leaves; `controller.followCursor(time, price)` puts another
chart's crosshair on the bar containing `time` at `price` without scrolling, and clears it when that
bar is off screen. `followCursor` fires nothing, so charts linked both ways cannot loop. The grid's
`CrosshairSyncLink` does the wiring (one hub per grid, one link per chart) and each cell draws
its own counts with a `ScenarioLayer` from the shared analysis summary.
`controller.showCursorAt(time)` is the older, view-only variant (`{ scroll: true }` scrolls).

## Hover, click and time mapping

- **Hit-test ids.** A primitive's `hitTest` returns `externalId`; the library hands it back as
  `param.hoveredInfo.objectId` (5.4, older: `param.hoveredObjectId`) on crosshair and click events.
  Scenario objects use `scn|<scenario id>|<part>` with part `line`, `inv`, `w<i>` (a wave pill) or
  `t<i>` (a target band). Give every id a prefix so owners can tell theirs apart.
- **`store.hovered`.** The controller copies the hovered id and the pointer position (pane pixels)
  to `ChartState.hovered` (`{ id, x, y }`, null when nothing is hovered or the pointer leaves).
  `ChartMarks` reads it with `useStore(store, s => s.hovered)`. It only changes when the id or the
  point does.
- **The card.** `ChartMarks` (one per chart) shows `ChartHint` for the hovered or tapped mark. A layer's click target
  asks the label first: `nearest([controller.labels.hitTest(x, y, owner, reach), primitive.hitTest(x, y, reach)])`.
- **Clicks and taps.** Use `useClickTarget({ order, touchHit, onClick })` (`features/chart/clickTarget.ts`), never
  `chart.subscribeClick`: a tap moves no crosshair, so hover information does not say what a finger touched. Add the
  overlay to `CLICK_ORDER`, which decides between equally near shapes. `touchHit` is the primitive's
  `hitTest(x, y, reach)`. `onClick(id, point)` gets what was clicked, for a mouse possibly another overlay's id (check the
  prefix), and null when nothing is left for this one. A finger reaches one overlay only: a label or pill under it, else a
  line, then a label or pill nearby, then a band.
- **`timeToLogical(t)` versus `timeToX(t)`.** `timeToX` snaps to the nearest bar and clamps before
  the first, which draws old points at the first bar. `timeToLogical` is exact for a loaded bar,
  interpolates between bars and extrapolates by the timeframe step outside the data; pass it to
  `timeScale().logicalToCoordinate(...)` (fractional and negative logicals are fine) for anything
  that may lie outside the loaded history.
- **`extremeSince(t, 'high' | 'low')`.** The most extreme non-spike high or low from the bar
  containing `t` to the newest bar; use it to extend a drawing to what the market has done since a
  stored snapshot. `lastClose` is the newest bar's close.

## Gaps, FVGs and pivots (#18)

`features/gaps/chart` and `features/pivots/chart`; `ChartMarketOverlays` is the container the chart screen passes as `overlays`.

- The bands draw at `'bottom'` (fills and edges); the selected outline at `'top'`; names are labels (`spots.ts`).
- `updateAllViews` is called about 18 times a frame: `ViewKey` keeps the computed views while the range, size, scale and bands are the same.
- Clicks and taps go through `useClickTarget` (above).
- Only the selected gap feeds `autoscaleInfo`, so one far gap moves the price scale and the rest never do. Selecting re-applies autoscale (`reveal.ts`).
- Hit ids are `gap:<id>` and `fvg:<id>`; each layer ignores the others' ids.
- `barOpen` anchors minute timestamps (`formed_at`, `filled_at`) to the bar that contains them.
- FVGs and pivots have no live events: they refetch 45 s after the chart's newest bar changes.

## Plans (#27)

`features/plans/chart`; `PlanLayer` is in the chart screen's `overlays`, so only the single live
chart draws plans: a plan is about now, and the grid and replay show none.

- Only the selected plan is drawn, on its perpetual or its analysed series (spot equivalents, `≈`).
- Entry (side colour, solid), stop (dashed) and liquidation (dotted) lines, the entry zone and up to
  three target bands, from the bar the plan was made at to its expiry, the right edge (taken) or the
  status change (ended).
- Its entry, stop and first target feed `autoscaleInfo`, not the liquidation or later targets.
  Selecting scrolls to the plan's bar (`reveal.ts`).
- Hit ids are `plan:<id>:entry|stop|liq|zone|t1|t2|t3`. A click reselects the same selection
  object, which reopens the details without scrolling.
- Its levels are named in the column ("≈ Plan stop").

## Positions (#37)

`features/account/chart`; `PositionLayer` is in the chart screen's `overlays`, before the plan.

- Lines only on the position's own instrument, at exact prices. Other charts of the same coin show
  `PositionChip` in the legend instead.
- Entry (side colour, solid, 2 px), each stop and take-profit (dashed) and the liquidation price
  (dotted), across the whole pane, each named in the column with a filled label.
- No autoscale: a far liquidation price must not squeeze the candles.
- Old positions stay, in the `muted` tone, with the time they were read.
- The levels change only when a drawn figure does (`toChartPositions` leaves out the mark
  price, the result and the read time), so a minute's poll redraws nothing.
- Hit ids are `pos:<symbol>:<idx>:<part><n>`, part `entry`, `stop`, `tp` or `liq`. A tap or click
  pins the card until the next one elsewhere.
