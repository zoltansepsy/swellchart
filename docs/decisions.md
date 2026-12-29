# Decisions and assumptions

The spec asks for every assumption to be logged here (see `technical-specification.md`, Overview).
Newest first. Each entry says what was decided, why, and what would change it.

## 2026-12-28 · Small points after the Layers menu (#132)

- **A grid cell's pointer box keeps its place free** at every width: names and wave numbers move or fold while it
  stands, rather than lie half under it. In the chart pointed at it goes to the half away from the pointer; where
  the crosshair only follows, it stands at the top. In a very low chart it stops under the top edge and lies over
  the “+n more labels” button, which is back as soon as the pointer goes to it.
- **The CME poll asks for a backfill only for missed trading time.** A long weekend or a holiday leaves nothing out,
  so it says nothing; a market with unknown hours counts as open.

## 2026-12-28 · Layers menu, left rail, open panels, small screens (#132)

- **Beside an open panel the chart screen is drawn narrower** (rows and chart, not only its labels moved in): the
  price axis belongs to the chart library and can only be beside a panel if the chart ends there, and the panel
  would also hide the Layers button. The plan had named `setCoveredRight`; this does its job without a second way
  to place labels. Where less than 360 px would be left (a narrow tablet with the Copilot), the panel stays over.
- **Layers is one name and one list**: the market row's menu, a phone's Market sheet, the command list. The rail's
  “Overlays” is gone, so the rail holds the markets, Market mood and the next release. Toggles are now named after
  their terms (“CME gaps”, “Fair value gaps”, “Your position”) and “Pivots” is “Swing points”.
- **The count in “Layers N on”** counts what draws something; the log scale is a setting and is not counted.
- **Market mood words share one warning** (“Market mood: tense, crowded long”): the same kind of thing, one press,
  one card behind it.
- **Small phone panes show six labels**, the nearest first. Your own entry, stop and liquidation, the price and
  every label with a warning are never folded away. Where such a pane folds a level label, sudden moves are only
  counted ("+n more labels").
- **Small grid cells show a short head** and the rest under the pointer. Both a narrow and a low cell count, so the
  threshold follows the cell and not the window.
- **A narrow grid cell's pointer box is short** (high, low, pointer) and stands only in the chart pointed at: the
  full box in all four covered their candles. Open and volume of a candle are read on the single chart.
- **Zoom presses add up** also when they come faster than the chart draws, and each is one step (the drawn bar
  width was read one bar too wide, so a press after a redraw went further).
- **No stray scrollbars:** the hidden news button and the hidden sentences of the rail and the panels stood outside
  their scroll areas, which gave the chart screen, and on a low window the whole page, a scrollbar with nothing to
  scroll.

## 2026-12-28 · Sudden moves on the chart (#140)

- **A mark is a label like any other**, so it cannot lie on a candle or on a level's name. Where the chart is full
  it is counted with "+n more labels" instead.
- **No candle, no mark:** a move whose candle is not loaded, or whose time falls when a futures market was closed,
  is not moved to a neighbouring candle.
- **Marks are neutral in colour** and carry only direction, size and length: nothing that reads as a cause or a
  forecast.
- **A replay shows none**, so nothing of the future can appear in it.
- **A span with more than 100 moves** marks the newest 100 and says so to a screen reader. At today's thresholds
  that is months of wild weeks.
- **"Show on chart" goes to the move** the way a selected gap does, loading older candles on the way. The request
  ends when the single chart it was for is no longer shown (4 charts, replay, another page, market or timeframe, the
  layer switched off, a failed load), so that the chart never jumps later. A move whose time has no candle keeps its
  card, which says why it is not marked.
- **A mark's line runs through at most one other candle.** A place further off is not used, and the mark is counted
  with "+n more labels": a long line across the candles does not say which one is meant.
- **Screenshot tests reach no other host:** a live chart in a story showed whatever the exchange sent.

## 2026-12-28 · Desktop and tablet chart: rows instead of the floating legend (#132)

- **One source for the phone and the wider screens** (`useChartFacts`): the same price state, warnings in the same
  order, the same level and target words. Two layouts, so a change of a rule is made once.
- **Warnings are never counted or folded on wide screens;** the rows wrap and the chart gets a little lower. Notes
  wrap too instead of “+N”: there are few of them.
- **The reading line stays on the chart** (Pro form), with its place kept free. The nearest gap moved to its second
  line, the only level the rows above do not already name.
- **The likelihood bars are gone from the chips:** the chip says “Count 1 35%” and the row says it is a ranking.
- **The context chip and the conflict button became warnings** with the same words as on the phone; a press shows
  what they said, with “Show Market mood” on a tablet and “Open 4 charts” on a desktop.
- **Candle length left the left rail and the tablet's header on the chart screen** and stands in the market row.
  Layers stay in the rail until the Layers menu comes.
- **“2 × 2” is now “4 charts”,** the term's name.
- **Distances say which side:** “75% above the price” (the phone's narrow cells: “75% above”), and the pointer line
  “above the invalid level”. The words “far below” and “far above” are gone.
- **A grid chart's head keeps its height** whatever is under the pointer: the longest the lines can be lies unseen
  under them.
- **A replay has no “Whole count”:** the replayed chart cannot show it, and a stored press would move the live chart.

## 2026-12-28 · Sudden moves in the app (#140)

- **Their own tab of the News screen** (the owner's choice over mixing them into the headlines): a move is not a
  headline, and putting it between them would read as if one of them caused it.
- **Today and all times are those of the browser**, as everywhere in the app. The Telegram message uses the time zone
  of the alert settings, which can differ.
- **"Show on chart" opens the market on 15m** at its newest candles. Opening the chart at a past time needs work of
  its own. (replaced by the entry above)
- **One move a line, opened in place**, with the same sentences as the Telegram message, so the two never disagree.
- **The message links to the move** (`/news?move=<id>`). Messages already sent keep their link to the chart.

## 2026-12-28 · Tree News in the news list (#140)

- **Posts in a row fold into one line** (the owner's choice over showing every post): official bodies and the feeds
  stay in sight on a busy day. Two posts are not worth a line of their own. Official accounts and hacks or outages
  are never folded.
- **"At least"** stands before the number when the loaded list ends inside a run: the server only says that the next
  item is a post.
- **A row that is being read is not folded away** when a newer post arrives: the line that would take it opens.
- **The title is text, the link stands beside it** ("Open", "Open on X"), with a touch area of 40 px on a phone.
- **Tree News is "Fast news"** where the app speaks of the source, and "Fast news (Tree News)" in the source filter.

## 2026-12-28 · A help panel (#132)

- **"On this screen" comes from the `used` field of each term**, checked against the screens: a few words a
  newcomer meets first, with their hint, and the rest one press away. A chart shows far too many words for one list.
- **Back closes the panel on a phone** by giving the open panel its own history entry. The other sheets have none,
  so back still leaves the screen there.
- **"Show me" goes to the screen, not to the spot.** It says when a word may not be there (no plan, no open gap),
  without asking the server whether it is.
- **The panel is 384 px wide on a desktop,** not the 400 of the picture: the width the app's sheets already have.
- **"Start the tour again" and "Show all hints again"** come with the tour (pull request 11).
- **Texts corrected:** a count's invalid level may end it on a touch or only on a close (an admin's setting and the
  pattern decide), and the position on the chart has one switch for all its levels.
- **After the review:** a closed panel steps back off its history entry instead of rewriting it, which would
  leave the same screen twice and one press of back doing nothing; "forward" onto it therefore does nothing.
  "Show me" first steps back, then opens its screen. The gap statistics keep their choices on back and forward.

## 2026-12-28 · What the news list and the chart get from the server (#140)

- **The old request answers as before.** Tree News items come only with `source=tree` or the new `all_sources=true`,
  so that a web app opened before this release sees no change.
- **The kind of a feed's item is fixed by its source** (CoinDesk and The Defiant: article; Fed, BEA, SEC, CFTC:
  government page; Coinbase status: notice), so that the web needs no special case.
- **"Official" is only an account on the list of official bodies, linked on X.** The same name on another network
  may be anybody's.
- **"Not in use" is written down by the worker** (`news_source.switched_off`): the switch is the worker's setting,
  and the API cannot know it. "Never connected" then means what it says.
- **A run of posts is folded in the web.** Only the run at the end of the loaded pages can be incomplete, and the
  answer says whether it goes on. Folding on the server would tie paging to one screen's layout.
- **Moves are ranged by when they ended,** and a page stays at most 100: a chart asks again for older ones when `more`
  says so. No new index: there are few moves.

## 2026-12-28 · Settings, Bybit account, copilot and notifications in plain words (#132)

- **"Followed markets" and "Watched markets"**, not "instruments": the word is not for beginners. URLs and
  code keep it.
- **Following no market is said where it is noticed** (notification tray, also above its events, and the top of
  the alert settings).
  The words are narrower than "no alerts": releases, news, road maps, sudden moves and the Bybit account still alert.
- **Values, defaults and limits are unchanged.** Only words and unit labels changed ("R" is now "to 1",
  "bars" is "candles"). Weights and other plain numbers of the analysis settings have no unit; their help
  says what scale they are on.
- **A cited gap or count is looked up when its chip appears**, to give it a name: once per cited item, and not
  again at count or gap events. The chip keeps the number the answer uses, so two items never read the same. A count
  also says its place in the ranking when the name was read ("now ranked 4"), or that it has ended.
- **`swings.atr_multiples` and `swings.percent_levels` are no longer on the analysis screen:** nothing reads them.
  Their values, defaults and the model stay, and saving the screen does not send or change them.
- **The tray names the market as "BTCUSDT · Bybit perp"**, not by the short name: spot, perpetual and CME must be
  told apart, and Bitcoin, ether and the S&P 500 all have CME gaps.
- **The bell keeps its number.** Its name is the button's tooltip and accessible name; the text check
  cannot see that, so those entries stay in `web/visual/text-known.json`.

## 2026-12-27 · Backtests and road maps in plain words (#132)

- **Results read "× risk", not "R".** `rText` gives the signed number and the unit stands beside it, as the
  words table asks. Values and rounding are unchanged.
- **Four figures in view, five under "All figures"** (open for now). The Simple view will close that fold.
- **Candle lengths read "1 day", "1 week"** on these screens, and "relative likelihood" is "share of the
  ranking".
- **Charts name their axes at 12 px.** The reliability chart writes the plain number of cases at each
  point and its caption says so. Where the points stand too close, the numbers are only in the table.
- **"Share won" says what the backend counts:** a trade that reached target 1 before the stop, which
  after costs can rarely still end with a small loss. Average win and loss follow the same split.
- **The plans table has short heads** and names the unit once above it. The full names are still read
  out, stand in the hints and on the phone cards.
- **A cancelled road map calls its open stages "Not done".** An old analysis is noted on the fold of the
  app's counts, where folding cannot hide it.
- **The road maps empty state changed too,** though the screen's file is not in the plan's list: it is where
  a road map screen says the next step.

## 2026-12-27 · Messages about sudden moves (#140)

- **Off until a member switches it on,** and it does not ask that they follow a market: the move is Bitcoin's.
- **Few, because moves come in bunches:** one an hour, since the moves of a wild hour are one story, with one more for a
  move at least twice as large as the last one told; five a UTC day, the fifth saying so. Fixed, not settings, until
  somebody needs another number.
- **Late is worse than nothing:** nothing in quiet hours or for a move 10 minutes old. A move held back by the hourly
  limit can still go out within those 10 minutes.
- **Only what left or waits counts** towards the limits: a message that failed or was dropped does not use one up.
- **The member's own time zone,** like every other message.
- **Tree News in the topic alerts is a switch of its own** (`news_tree`), off: posts are fast and anyone may be wrong.
  The same words choose the topics and the same hourly limit holds. A post is named as somebody's: `Post by @handle`.
- **Nothing in a headline becomes tappable,** in the move and the news messages alike: no address, @name, hashtag,
  cashtag or bot command (`/stop` in a headline would unlink whoever tapped it).
- **One article, one alert,** also when it arrives from its own site and from Tree News: the same title or link is not
  told twice in 24 hours.
- **A move's message opens the chart** until there is a list of moves. The `news_tree` switch waits for a news list
  that knows Tree News.
- **`news tree-forget` also blanks what alerts hold of Tree News;** messages in Telegram chats stay.

## 2026-12-27 · The total market cap screen, and faults of its source (#142)

- **Faulty samples are left out when read, not deleted.** The source has faults lasting longer than the
  checks before storing allow for. A sample is taken for one only when its total is more than 5 % off the
  samples around it while Bitcoin's part and ether's part each stay within 2 % of theirs. Bitcoin alone is
  not enough: in a real crash other coins usually fall further than Bitcoin. Where ether's share is not
  stored, nothing is left out, so some faults may stay. This would change with a second source to compare.
- **The judgement is kept by the server process and made in the background.** Judging years of samples
  takes seconds, so no request waits for it: for the first seconds after a start the line is shown
  unjudged. It starts with the first request, is made again once a day, and a failed one keeps the old
  result and is tried again after ten minutes. After the first, only the newest hours are judged at a request.
- **When the newest samples are left out, the screen says so** and names the last one shown.
- **The screen draws its own line** and shows no change or comparison: samples are context, not prices.
- **It shows the newest 1,000 periods of the chosen length;** 1w reaches the start, shorter ones do not.
  Every time on it is in UTC.

## 2026-12-27 · The phone chart: rows around it, nothing over it (#132)

- **Nothing lies over the candles on a phone in portrait.** Price and count stand above the chart, warnings in a
  row of their own under them; candle lengths, your position, the chosen count's levels and the counts to choose
  from stand below. This replaces the first step below.
- **Never hidden:** your own stop, liquidation and amount at risk, the invalid level, late or old prices, and every
  warning, in words or counted as "1 more warning". The rest is behind "Details".
- **The scale puts the candles first.** Your stop, entry and next take profit are pulled into the picture only while
  the candles keep 60% of its height.
- **Targets the price has already been at leave the chart,** so that they do not look like targets ahead.
- **A turned phone** shows the chart and one line: the price and the first warning.
- **A low phone screen** has a volume pane of 48 px, closed while the price pane would still be under 240 px.
- **A CME gap is named without its price,** which its card gives.
- **Release names and news marks have rows of their own on a phone:** while one is in view, the scale keeps the
  candles out of them, and a release is named by its short word ("CPI") rather than a dot, also next to the
  newest candle.
- **“Show on chart” here:** what it says about the view is a row above the chart, with its buttons, and
  “Details” has a “Whole count” button that closes the sheet. While a whole count is shown, targets already
  reached are drawn again.
- **One figure for what a position can lose:** the server's, as on the plan card. With only a
  trailing stop it says "No fixed limit" too, and the stop beside it says "Trailing stop".
- **Levels and targets are judged by the last closed candle of the chart,** so that nothing flickers or changes the
  chart's height while a candle runs, and so that a replay judges by its own past.
- **Left for later:** "1 day" and "1 week" in the strip of candle lengths.
- **What would change it:** how the owner finds it on their phone.

## 2026-12-27 · Show on chart shows the whole count (#132)

- **Why:** counts begin hundreds to thousands of bars back, so the chart's usual view showed only the tail of the
  last wave, or nothing.
- **The narrowest bar is lowered for this view only** (0.5 px to 0.03 px): elsewhere the usual limit keeps a zoom
  from running away. A phone then fits more than 6,000 bars.
- **The price labels get their own room on the right:** on a phone their column is a third of the plot and covered
  the newest waves. The count is drawn narrower instead.
- **Its wave names come first** (owner: the waves are expected on the chart). Targets, the invalid level, plan and
  gap labels give up their name for them; one's own levels and the price never do. Only in this view: elsewhere the
  usual order holds.
- **The log scale is a temporary override,** above a price ratio of 5, not a change of the stored setting: the user
  asked to see a count, not to change their chart.
- **It is asked for, never automatic:** picking another count leaves the view where it is, so comparing counts does
  not move the chart under the user.
- **“Back to the newest bars” lives in the same line as the message,** because the chart had no such control before.
- **A count that cannot fit shows its newest part,** where the levels that matter now are.
- **On a phone the button is behind the (i):** beside the chips it pushed them away, and on its own line it made the
  legend cover more of the chart's labels.

## 2026-12-27 · Labels and the legend (#132)

- **The layout remembers its last choice on price ticks only.** The margin that keeps a label from coming and going
  with the price also remembered a passing state, such as the scale before the legend was measured, so the same chart
  could look two ways. Any other change now starts from nothing.
- **The legend of wide screens is kept free of labels,** as the phone's lines already were.
- **A gap's name that stands far left of its band has a line to it,** which may enter the newest candle's column when
  that is where the band starts.
- **The 2 × 2 grid's stories are checked at desktop widths only:** the app has no grid below them.
- **What would change it:** labels that come and go while a chart is left alone.

## 2026-12-27 · Market names, groups and what only Bitcoin has (#142)

- **Ether and the S&P 500 go by names that stand alone** ("Ether, perpetual (Bybit)"), since ether spot and
  perpetual share a symbol. Bitcoin's names are unchanged. Alerts and the daily brief use the same names,
  so their texts for these markets change too.
- **"Bitcoin only" is said where something would be missing,** and the switches for wave counts, fair value
  gaps and the trend filter are left out on other markets. The app decides by the coin, not by a setting:
  switching ether wave counts on later needs these places changed with it.
- **A market is listed once its feed has delivered a bar.** With no such market at all (a new set-up),
  all are listed, so that the app is never empty because no worker has run yet. This holds for the lists
  one chooses from only: a CME product that is switched off has no feed, and its history, its name and
  Bitcoin's CME gaps stay. Settings says of such a market that it is not listed.
- **Stored gap alerts keep the market's key in their text; the name is put in when one is shown.**
- **The copilot suggests gap questions for another coin only where that coin has a watched CME future,**
  so that nobody pays a message for a refusal.
- **A phone's two lines name the market in the fewest words that tell it apart** ("Ether spot", "Ether
  perp"); Bitcoin stays "BTCUSDT".

## 2026-12-27 · Alert links open what they name (#142)

- **`/gaps?gap=`, `/scenarios?scenario=` and `/chart?instrument=` are read,** as `/plans?plan=` already was:
  the app switches to the item's market (a wave count also to its timeframe, a fair value gap to its own)
  and opens the item. A market alert keeps the timeframe, since the link names none.
- **A gap or count that no longer exists** is opened all the same, and its details say so. A market that is
  no longer watched is said in the chart's status line, and the chart stays where it was.

## 2026-12-27 · Sudden moves: found from stored candles, shown with what was published (#140)

- **Closed one-minute candles, no second price connection:** a move is seen some seconds after the minute closes, which
  is soon enough to look up what was published.
- **Large in itself and for the hour, on two markets:** 1.2% in 5 minutes or 2% in 15 is rare enough to be worth a look;
  six times the usual keeps wild hours from reporting all the time; spot has to move with the perpetual, so that one
  venue's fault is not reported.
- **Measured from the extreme to the last close.** A wick that went out and came back within a minute on both markets
  therefore counts as a move back.
- **One swing is one move:** the pause, and after it only once the price has been calm since the last move. Inside the
  pause a move is reported when the price went clearly further, or turned in a move twice the size it would have to be:
  a small bounce is the same swing, a crash after a rise is not.
- **Bitcoin only, by name,** so that a market that gets candles later is not watched by that.
- **Beside a move, not its cause.** Posts of official bodies, headline desks and the US president stand there even when
  no word matched: a sudden event may move the price without any of our words. Unlisted accounts never do.
- **Only the same title is joined,** when the list is read (case, punctuation, links and lead words such as "BREAKING"
  apart). No joining on shared words, as already decided for the news list: it puts later, even opposite, news under an
  earlier headline.
- **A headline reads as it did when the move was found;** a later edit is only noted, so that no wording written after
  the move looks as if it stood there before it.
- **Published or listed in the time:** a feed is read some minutes late, so the source's own time counts too, and is
  given with each headline.
- **Tree News connected** means connected without a break from the start of the headlines' time. It does not mean that
  nothing is missing.

## 2026-12-27 · The phone chart's text leaves the candles, first step (#132)

- **A phone in portrait shows two lines in the chart's corner:** market, price and change, then the count's
  name. Under them only what must not be missed: the first warning in words with the others counted, and
  the own position (stop, what it would lose, liquidation).
- **Everything else is one press away, behind "Details",** which shows the same legend as before in a sheet.
- **The label layout is given the room of these two lines** as a reserved box, so no chart name lies under them.
- **A stopgap.** The whole phone chart replaces it; desktop, tablet and a turned phone are unchanged.

## 2026-12-27 · Label layout, after its review (#132)

- **A warning is never cut.** "no stop" and "old" stay whole on a 360 px phone: the name before them gets shorter, and the
  column may then be wider than its share. The card shows warnings first, also in its short form.
- **Who must stay on a low pane:** of a plan only its stop. Then, in order, your own levels, the price now, the invalid
  level, the plan's stop and entry, targets.
- **The strip at the newest candle** is free of names but not of wave numbers and the names of counts that end there.
- **A tap on a phone shows the card first,** for every mark; "Details" opens the rest. A mouse click opens details at once.
- **A target area has one price,** its near edge, on the chart, in the legend and in the card, which says "From … to …".
- **The old legend still covers names on a phone.** Nothing is done about it here: the change that moves the legend off the
  chart is merged together with this one.

## 2026-12-27 · Tree News becomes a news source (#140)

- **Why:** the feeds are read every 5 to 30 minutes, too slow to say what was in the news when price moves
  suddenly. Tree News pushes headlines and posts within seconds.
- **Social media stays excluded except for this one feed,** by the owner's decision, with the operator's agreement.
  This replaces what the entry on the news sources says about Tree News.
- **Context, never a signal:** it changes no count, plan, likelihood, size or backtest, and gets no good or bad label.
- **Nothing is connected yet.** This step is only the room for it: the source `tree`, a few empty columns and an index.
- **Only what asks for it reads it.** Lists without a source filter, chart marks, topic alerts, the daily brief and
  the export keep to the seven other sources, so that storing the first item changes nothing a member sees.
- **A release can be taken back:** a source that the running version does not know is skipped. Versions older than
  this one fail on a Tree News row: delete those rows before going back further.
- **What would change it:** the operator or the owner withdrawing, or terms that forbid the use.

## 2026-12-26 · Label layout (#132)

- **One layout for all chart labels** (`features/chart/overlays/labels`): a layer only asks for labels; pure functions place
  them, one primitive draws them. Screenshots accept text on text once it is a baseline, and each layer placing its own texts
  cannot prevent it. Every layer of the price pane uses it; the owner approved the look on 2026-12-26.
- **The axis numbers are blanked through the candle series' `tickmarksFormatter`,** not `localization.tickmarksPriceFormatter`
  as the plan said: the latter also formats the scales of volume, RSI and MACD, which have no boxes.
- **A spot's leader point is a function** (`leader?: () => Point | null`): a fixed point would be stale after a pan.
- **The last-price box is off while there are level labels:** it would lie on a label's box. Whoever fills the column gives a
  "Price now" level.
- **Putting the chart back takes one reach into the library's options:** `rightOffsetPixels` cannot be unset through
  `applyOptions`, so it is deleted from `chart.options().timeScale`. `LabelLayer.real.test.tsx` fails if that stops working.
- **On a pane too low even for the labels to keep,** the least important of them go too: no overlap comes first. About
  80 px hold two stops and two liquidations; the library cannot set a least height for one pane, so none is set.
- **Levels of different positions never share a label** (`group`), and "…, 2 orders" is opt-in (`fold`), for take
  profits only: a stop or a liquidation that disappears into another one hides a price that matters.
- **A release's dot may lie over candles** (`shortOver`), names never: otherwise a release could not be reached
  where the price runs low in the pane. A news count without room is left out and counted in "+N more
  labels": a bare number said nothing (2026-12-27).
- **News marks are at least 64 px apart** (28 before), so that "31 news" does not touch the next one. "News marks start
  here" is now said in the news card.
- **The hover cards became one** (`ChartHint`), fed by what each layer says about its marks (`useMarks`).
- **Not done:** the top number of a lower pane's scale can still sit at the pane's edge, and the crosshair's date can
  lie on the time scale's names while pointing.
- **The candle series' `formatter` is replaced while there are labels,** not only the tick formatter: the library sizes
  the axis from it, so decimals there made the phone's axis 92 px wide. The crosshair's axis label is whole too.
- **The column and the pills are plain rectangles and paths only where round** (wave pills): a rounded path per box
  was the largest part of the drawing.

## 2026-12-27 · A target price has been at counts as reached (#132)

- **Why:** targets reached weeks ago read as lying ahead once price had come part of the way back, because only the
  last close was looked at.
- **Reached:** the last close is past the area, or the wave in progress has touched its near edge. For the second
  the web uses the wave's stored end. It is never farther than the market went, but can lag it (the engine leaves
  it out of what counts as a change), so a reached target can show late, never wrongly. A finished pattern has no
  such point for what follows it: only the last close tells.
- **Reached targets do not end a count:** only its invalid level does, and the card says so.
- **One price where both ends of an area read the same,** and “last changed” instead of “as of”.

## 2026-12-27 · CME ether futures, ready to load and hidden (#142)

- **`ETH@cme-continuous` (50 ether) with `MET@cme-continuous` (0.1 ether) as its filler,** both on the
  `cme-crypto` session, both `watched = false`. Nothing is requested from Databento until ETH is bought by
  hand and added to the active products. History from 2021-02-07; MET from 2021-12-05.
- **One price step, today's 0.50.** CME raised it from 0.25 on 2021-12-06 (notice SER-8875, read from search
  results: CME's pages refused automated requests; `cme check` is the proof). The 2021 contracts log a
  definition mismatch and load; their .25 and .75 prices are stored exactly and shown rounded.
- **ETH is last in the product order,** so a run over the active products treats the others as before.
- **Ether gaps get a spot price from Binance's ether spot,** a constant and not a setting: nothing is counted
  or planned on it. `ETH` joins the default gap markets; a stored list replaces the default.

## 2026-12-27 · Ether spot and perpetual, candles only and hidden (#142)

- **Two feeds, `ETHUSDT@binance-spot` and `ETHUSDT@bybit-perp`,** tick 0.01 (checked against both venues'
  instrument lists on 2026-12-27). The history starts at the first bars the venues give: 2017-08-17 04:00
  and 2021-03-15 00:00 UTC.
- **`watched = false`.** The feeds run and nothing else: the pipeline drops the bars of an unwatched
  instrument, and members cannot pick it.
- **`waves.instruments` is not extended.** The list is part of the fingerprint of the wave settings, so adding
  to it would discard every stored Bitcoin count. Fair value gaps and plans follow the Bitcoin series, and
  proximity alerts, the trend filter and the market readings are fixed to Bitcoin; tests hold each of these.
- **The ether perpetual is not marked `perp` in the sources:** funding, mark price and risk tiers need lot and
  tick sizes that only planning uses. A source marked so without them now logs why and fetches its bars.
- **An open Bybit ether position is now linked to the instrument** (by symbol, as Bitcoin's is). It gets no new
  kind of warning. Its lines can show on an ether chart once that chart exists.
- **Spike and hole checks cover both ether series,** each confirmed by the other. Stored spike peers merge with
  the defaults key by key; a stored hole-check list replaces the default, so a system that has changed it adds
  the keys by hand.
- **`backfill --end` takes a Monday 00:00 UTC only** (`--any-end` overrides): a staged load is archived between
  the stages, and a stop inside a week would leave that week's 1w bar built from a part of it.
- **Ether comes after Bitcoin in the backfill order,** so a command without keys finishes Bitcoin even before
  the migration has run.

## 2026-12-27 · Tree News: what is shown, and how the connection behaves (#140)

- **Off until switched on** (`TREE_NEWS_ENABLED`), and the owner sees the account list first.
- **A list of accounts, not a ranking:** official bodies, headline desks, exchanges, security researchers and crypto
  reporters, firms and well-known people, each with a public reason. The owner wants to use what Tree delivers, so
  outlets and well-known people are on it; the word lists keep their private remarks out. A security researcher's or reporter's hack with a sum counts as
  crypto news, as on a crypto news site.
- **Articles of every outlet are shown while the app is a closed beta** (the owner's decision); the sources' terms are
  checked before it is opened to others. The items stay for signed-in members, with no public page and no export. An
  item is named after the site of its link.
- **A doubt about who wrote something holds it back.** A quoted post usually comes apart from the account's words;
  where it does not, what follows a sign of a quote is cut off, and a marked quote with nothing to cut is not shown. A
  notice or a government page without a checked link on a listed host is of unknown kind, except where Tree itself
  says the origin (`Terminal`, `Bloomberg`, `Binance EN`, `usGov`): no poster sets that.
- **The writer's own name is no subject.** An exchange that says its own name is not news of the market, so a listing
  notice that names only the exchange is not shown.
- **One refusal is not yet "not allowed".** The old and the new worker overlap in a deployment, and the server may turn
  one of them away: a second try follows after a minute, and only a second refusal waits an hour.
- **A repeat is measured against what was shown,** not against a held back copy: else an unknown account that posts
  first would hide the listed one.
- **An item without text** (a picture alone) is not stored; one without a safe address is stored without a link.
- **Missed items are asked for after a break,** for the break alone and at most its last day, and never count as live.
- **Held back items go after 30 days, whole:** an item with any version that was shown stays.
- **Seen on the real feed:** without a key very little arrived. Three days of the list of recent items were then used
  to check the rules: most repeats of one event carry Tree's mark, but not all, so a large story still shows several
  times.
- **What would change it:** what the first days of collecting show.

## 2026-12-27 · The total crypto market cap is sampled and kept (#142)

- **Samples and a line, not candles:** the sources give a figure for a moment, not trades. What happened between two
  samples is not known. It has its own tables, and nothing that reads candles (swings, counts, alerts, plans, the
  copilot) can start on it.
- **CoinMarketCap is the series shown,** by the owner's decision: it has five-minute samples from 2017-08-17, so the
  history does not start only now. It is the address the web site itself uses, not a documented API, so it can change
  or stop any day. That is the reason to store it.
- **Terms:** the app is a closed beta with one user; the sources' terms are checked before it is opened to others.
  Each series is shown with its source's name and link. A refusal stops the loading and is not worked around.
- **CoinLore stays as a spare,** collected from the day it is switched on, in case the first one stops. The two are
  never joined into one line.
- **Both shares are stored** (Bitcoin's and ether's), which give the total without either. A share the source does
  not give is null, never zero.
- **One rule for wrong values where both sides are known** (CoinMarketCap, live and history): a single sample more
  than 10 % off both sides, or up to six in a row more than 50 % off, are left out. This loses a real move that
  lasts one sample, and keeps a wrong value that lasts longer; the loader prints the jumps it keeps, to be looked at.
- **CoinLore waits instead,** as nothing is known of what comes next: a move of more than 10 % is stored once three
  readings agree.
- **A frozen source is stored as it speaks.** "Not updating" is what the route says, not a reason to drop rows.
- **What would change it:** a source refusing, or terms that forbid the use (stop, and delete if they ask).

## 2026-12-26 · Wave counts in plain words (#132)

- **Screens, tabs, palette and settings say “Wave counts”.** The address `/scenarios`, API and code names, stored
  settings keys and Telegram links stay.
- **One place turns a count into words** (`plain.ts`), so the list, the details and the chart cannot say different
  things. The engine's own position text (“wave 3 in progress, subwave 3 of 5”) stays under the phrase.
- **The side of “Invalid below / above” is derived in the web** from the pattern, wave and direction, because a
  count does not carry it. It mirrors `hard_level` in the engine: change both together. Sending the side in the API
  would replace the copy.
- **Distances say “the last close”, not “the price”:** they are measured from the last candle the app has loaded.
  The app claims a level or a target is passed only from a close that is not older than the count and not a spike,
  and says it will check the count again, since only the engine ends a count.
- **The list opens all counts, as the Pro view does;** “Hide the other counts” leaves the five on the chart.
- **Old names are left where other changes are under way** (the chart's canvas and old legend, plans, road maps; the
  colour tokens keep their code names). The text check now
  fails on “Scenario”, “Inv” and “T1” to “T3” in every story but those listed in `web/visual/text/old-words.ts`.
- **Stories that force the desktop layout are tagged `desktop-only`** and the text check leaves them out at 390 px:
  the app never shows that layout there.

## 2026-12-26 · Gaps, market mood, news and the watch list with names (#132)

- **The CME price and the spot price stand apart.** A card shows the spot price among its figures and the CME price in
  its sentence; the table has a column for each. "Away from price" is worked out on the gap's own market (for a CME gap
  the late CME price), so the line above the list says that, with the time.
- **"Open for" only while the list holds open gaps.** The age is the time since the gap appeared, which is not how long a
  filled gap was open. With filled gaps listed the column is "Appeared" and reads "… ago".
- **A card names the year only when it is not this one** ("S&P 500 gap, 18 Dec"): gaps can be years old.
- **The chart's own words are unchanged:** its labels and hover cards still use the old gap names until the chart work
  reaches them.
- **The table or cards is chosen by the room the list has,** not by the window: the details panel takes a third of a
  laptop screen. The price: at 1280 px, opening the details turns the narrow table into cards.
- **The watch list is first in the market panel,** then market mood with the next release. The note that the release
  calendar is out of date is now below the list and may need a scroll to be seen.
- **Release names stay as the alerts write them** ("CPI", "Fed statement", "US jobs report"), so the card and a
  Telegram message do not call one release two things.

## 2026-12-26 · The plan card: warnings first, eight figures, folds (#132)

- **Why:** the card about a person's money listed everything in one long run, with the warnings below the figures.
  Now the warnings come first, then the person's own position, then the plan in eight named figures. The rest is one
  press away. A test holds the card's numbers against what it showed before, on the same data: none went, none changed.
- **"Plan stop" only beside "Your stop":** on a plan without a position the figures are plainly the plan's and keep the
  short names; the converted prices say "≈ Plan stop" as on the chart.
- **Reward to risk keeps two decimals** ("2.03 to 1") and distances keep theirs ("2.09% below the entry"): rounding
  did not change with the wording.
- **The journal form names the price by what happened** ("Price you paid" or "Price you sold at"), so that a short is
  not told it paid its entry. The entry fields stay as the API has them: no size and no time.
- **Buttons stay as they are** (no "More" menu yet): nothing is hidden by moving them.
- **Ruler names are placed for the measured width**, not for the narrowest ruler: a name stored as a share of 280 px
  stood over another mark on a wide card. A narrow ruler says which target it could not name.
- **An ended plan raises no alarm:** its warnings stay, as what was said when it was made.
- **A closed hint builds nothing:** its card is made at the first opening, and all hints share one reading of the
  screen size, so that a long list of cards stays quick.
- **The plans table has no hints in its heads at phone width:** they cut the head "Entry" there, and the card one
  press away has them all. A matched trade reads "0.12 BTC at 101,250.0", not "@".
- **The text check no longer reports a line at the edge of a scrolled list** when a box around the whole list ends
  there too: where the list stands is not a fault of the text. Only a line that scrolling can bring into sight as a
  whole counts so: not one taller than its list, nor one before its start.

## 2026-12-26 · A check for texts that touch and numbers without a name (#132)

- **Why:** labels on the chart lie on each other and many numbers have no name; screenshots accept
  both once they are in a baseline. The rules are in the README ("Texts that touch").
- **The list names what was found** (the pair or the text, with a count; no places or sizes), so
  that a new finding fails even when another went away. A number per rule would have let a swap, or
  several fixes and one new overlap, pass. R4 and R5 stay numbers. The price: a changed text needs
  an update of the list. The list is deleted when it is empty.
- **The canvas is read by wrapping its drawing calls** in the page, so the app has no code for the
  check. It knows the main count's wave numbers by their pill's height.
- **Every other host and every socket is cut off,** `Math.random` is seeded and animations are off,
  so that a run gives the same numbers again; each story is read twice and must agree.
- **A CI job of its own,** so the screenshot job takes no longer.

## 2026-12-26 · Words and hints (#132)

- **Why the names changed:** the app used trade and code words for the same things ("Scenario", "Inv", "T1", "FVG",
  "R:R", "Inspector"). A newcomer cannot guess them, and two names for one thing read as two things. One list of terms
  now names everything; the header's panel buttons are "Details" and "Lists" from this change on, the screens follow.
- **Where the plan's texts differ from the app, the app won:** an armed plan is one whose entry was reached; there is a
  "Dismissed" plan status; the count statuses keep the names the app shows; "minor gap" means a daily pause, not a size;
  a zone's strength is a sum, not 0 to 1; the gap guideline counts fair value gaps too; the soft level is crossed by a
  close, not a wick; "few" is written by the backtest report only; the calibrated figure is matched by share of the
  ranking.
- **Left for later:** the sentence "If you hide them, the app reminds you" (no reminder yet), and the test that every
  term is used (it lists what no screen shows yet).

## 2026-12-26 · Two personal settings for the Simple and Pro views (#132)

- **`display.view`** (`simple`, `pro` or nothing) and **`display.seen`** (the first-visit hints already shown, from a
  fixed list) are part of the personal settings' JSON: no migration, and they follow the member to another device.
- **API, worker and web are deployed apart,** so a stored view or `seen` key that a version does not know is read as
  not chosen or not seen, and dropped when that version next saves: the hint then shows once more. A change that names
  one is refused. Every other wrong or unknown setting is still an error.
- **A missing field or a 422 means "not stored".** The web app is deployed apart from the server, so it may meet one
  that does not know them.
- **A save locks the member's row** (`change_overrides`): two saves at once, from two tabs or devices, both stay. The
  list `seen` is replaced as a whole, so two devices adding to it can lose one word, and a hint then shows again.
- **Neither is a trading setting:** saving them reloads no plans or account figures, and a backtest run's snapshot
  leaves them out (an older worker or server could not read it).
- **`GET /me` has `member_since`,** the member's own date, for the default view. The admin's list of members does not
  carry it.
- **Going back to a server from before this** would fail to load the settings of a member who has one of the two
  stored: it refuses the fields themselves. Nothing writes them until the views exist; after that, roll forward.

## 2026-12-25 · The market readings are kept for good (#113)

- **Why:** they are the record of what the sources said at the time, which later studies need. Binance gives 30 days
  back, so what is deleted here cannot be had again. It costs about 17,500 small rows a year.
- **Replaces "Kept 120 days"** below. 120 days is now only how far back the first read of the volatility index goes.
- **`fetched_at` is when the stored value was first stored:** reading the same value again leaves the row as it is, a
  changed value takes the new time.
- **No read grows with the table:** the route and the job ask for one newest row, or for the 30 days up to it.

## 2026-12-25 · News headlines, part 3: the daily brief and alerts (#114)

- **One rule for what counts,** the marks' (`marking_version`, `NewsStore.marks`): the first version of an item that is
  relevant and on an important topic, live, at the time it was received. So in the marks and the brief an edit that first
  makes an item important counts at the edit, however old the article is.
- **Alerts leave out old articles:** an edit is sent only when it was received less than an hour after the item's first
  version was published (its arrival when the feed gave no time). A first version has no extra limit beyond `live`: a
  one-hour rule would drop real SEC and CFTC news.
- **Alerts apply the rule one topic at a time,** so that a member with one topic on hears of an item that was first on
  another. Exchange news gets no mark and is not in the brief; it is alerted the same way.
- **All topics off, at most 4 alerts an hour** (1 to 20, over the last 60 minutes), official sources first, then the
  oldest. The one that reaches the limit says that more are in the app. What the limit leaves out is sent later only if
  its ten minutes are not over. Two workers overlapping during a deploy can exceed the limit by one; not worth a lock.
- **Alerts are queued within 10 minutes of receipt or not at all, and a queued one not sent within 10 minutes is dropped**
  (quiet hours that began meanwhile, or an outage of the worker or Telegram). None in quiet hours, and what arrived in
  them is not sent after them: the brief has it, except exchange news.
- **Once per item** (`news:{item_id}`, a unique index): a later edit or another topic sends nothing new. Two sources with
  the same news are two items, so a member can get both; the hourly limit is the guard. No matching of titles.
- **The brief** shows at most 5 headlines on important topics received from the last brief's due time to this one's (at
  most 7 days, a day without a last one), so a late brief repeats nothing, official sources first, then by topic, then the newest, titles cut to 120 characters. It does not follow
  the alert switches. A message that is too long loses the openings, then the changes, then the news, then markets.
- **Never given to the model:** headlines are added to the message after the sections are written.
- **A headline is text from other people:** cut first, then escaped. A word joiner after their dots keeps web addresses
  written in a title from becoming links; the message's own link goes to the News screen.
- **Deploy order:** the migration `20261225000501_news_alerts.sql` before or right after the worker. Until then a news
  alert cannot be stored: the job logs an error for each member who is due one.

## 2026-12-25 · Market context, part 2: positioning and volatility (#113)

- **Context, never a signal.** No count, plan, likelihood, size or back-test reads it. No green or red, and no words on
  what tends to follow a reading.
- **Binance's all-accounts long/short ratio is the default,** Bybit's the other choice (`context.ratio_source`). One
  setting, no fallback, never mixed: the source is part of every stored row's key. At one hour they read 0.58 and 0.65
  long.
- **A refusal changes nothing by itself.** Whether Binance's futures address answers the production server is not known.
  It is logged once for each new kind of failure and shown on the card with what an admin can do.
- **Thresholds,** starting values, not measured, shared: crowded from 1.5 standard deviations off the 30-day mean; calm
  at or below 0.85 and tense at or above 1.15 of the 30-day mean volatility.
- **A word needs 480 of the 720 hours,** else there is none; a value over 3 hours old gets none either. The 30 days end
  at the newest value.
- **Kept 120 days** (since replaced: see "The market readings are kept for good"). Binance gives 30 days back, so 90
  days of the ratio exist only after 90 days of running. The same holds after switching to Bybit: its series starts with
  the last 30 days.
- **The chart's chip names every word that is not "Normal",** "Calm" too, though only "Crowded" and "Tense" are in the
  warning colour. On Bitcoin charts only, since the readings are Bitcoin's; the release part is on every chart.
- **Nothing from after now is read.** An answer's hours outside the asked range are dropped, a stored row ahead of the
  clock is passed over, and an answer with no hour at all is `changed`, not a success (every request covers a day).
- **30 seconds for one whole request,** headers included, as the news feeds have it.
- **The app ages the words itself:** over 3 hours old by the server's clock the word goes, also when a refresh fails.
- **The card keeps to values:** what the two readings count is behind one info button; the row labels name the market
  and the source.
- **Not an alert.** Nothing is sent about a reading.

## 2026-12-25 · News headlines, part 2: marks on the chart (#114)

- **One mark is one item of one source,** as in the list. It sits at the time its **marking version** was received: the
  first version that is relevant and on an important topic. An item edited into a hack a week after it arrived is marked
  at the edit, never at a time when the app could not know it mattered. That version must itself have been received live
  (an edit found after an outage was not seen as it came out); a first read leaves none. A later edit that makes the item
  unimportant or irrelevant moves and removes nothing. The title and link are the latest version's, the topic the marking
  version's (it says why the mark is there); "Edit seen" only for a version newer than the marking one.
- **Which get a mark:** relevant and on an important topic (hack or outage, ETF, regulation, US macro). On 4h and 1d only
  official sources (Fed, BEA, SEC, CFTC, Coinbase status): media write about these topics every day, so every bar would
  be full. 15m goes back 14 days; all timeframes hold at most the newest 500, by the mark's time; 1w has none.
- **The chart says from when.** Collection began on 2026-12-25. `GET /news/marks` answers `since` (the first stored read
  of the sources in question, the 15m window, or the oldest of 500; those that arrived together with the first one cut go
  too), and the chart writes "News marks start here" there, or "No news marks this far back" when the view ends before
  it. A source added or first read later is not shown separately. It claims nothing about news before, or about a later
  pause of the worker.
- **At most one glyph per 28 px:** bars are grouped into cells of a power of two, aligned to the epoch; a glyph sits on
  the bar of its newest mark, so never before any of its marks, and takes in a neighbour that would come too close.
  Decided in whole bars, so panning never regroups. News from a closed market goes on the next bar.
- **A third row at the bottom of the price pane,** above the release names, also when those or the trend strip are off.
  On a price pane lower than 512 px the space under the candles is less than the three rows, so a glyph can cover the
  lowest candle's wick; accepted, rather than squeezing the candles.
- **For the keyboard a button,** seen when it has the focus, lists the marks in view: a mark is drawn on a canvas.
- **Single live chart only,** on by default; not the grid or replay. Neutral colours, no word on price.

## 2026-12-25 · Bitstamp fills in only before Binance's first stored bar, also after a resume

- **Fault:** a read of the bars after a time took the window's first bar for the series' first one, so each incremental
  run and each resume of the 1d and 1w swings could feed Bitstamp's bar in place of Binance's (on 1w, every week's).
- **Now** such a read takes history only when the wave series has no bar stored up to that time.
- **A change of the Bitstamp series counts only up to the wave series' first stored bar.** A change log that no longer
  reaches the stored version still counts as "everything changed", for either series: what it changed is unknown.
- **Stored levels** that were fed a Bitstamp bar keep it until they rebuild; a new `ZIGZAG_VERSION` rebuilds each once.

## 2026-12-25 · Road maps, part 3: the engine's view and measuring a zone (#105)

- **Read only.** It reads stored counts, swings and gaps; nothing in `waves/` changed, and no count, plan, likelihood or
  backtest reads any of it. It is not a trade signal. No migration.
- **Five verdicts** for each shown count (rank within `shown_per_timeframe`, not invalidated or superseded), from its next
  move (`next_move`) and its nearest target not reached yet that is still ahead: agrees (the stage's direction, the target
  overlaps its zone), stops short, lies past, no target, disagrees. A target the engine already counts as reached (it does
  as soon as price touches its near edge) is kept while price stands in it, here and in measuring: that is when the stage
  is being reached. For a finished impulse or diagonal the move and targets
  are its correction's (#106); any other finished count has no target.
- **Sums are labelled as what they are:** the relative likelihood of the agreeing counts of one timeframe, never the
  probability of the road map. A calibrated figure shows beside its count, with its sample size.
- **The plan instrument is read through the BTC wave series,** and the app says so. Another instrument that is not analysed
  has no counts; a done or cancelled map compares nothing.
- **Old analysis** (more than one closed bar behind) is shown with the time it is from. For a CME instrument the bars are
  counted to its last closed minute, so a weekend ages nothing; the limit: a CME feed that stops is not seen here (the
  feed health shows it).
- **Measuring** lists only stored levels, each with its source: target zones of the shown counts, not reached or holding the price; open primary
  CME gaps (as spot equivalents at the current basis off the CME instrument, left out without one, and left out while
  their fill state is not tracked, which the answer says when one lies in the zone); and 0.236, 0.382, 0.5, 0.618 and 0.786 of the last four confirmed legs of the 1w
  coarse, 1w medium and 1d coarse swings, on each level's own scale (a leg found on several levels once, dated from the
  finest). The provisional extreme is never used. At most 20,
  nearest to the zone's middle in log price first; with none, the app says so and names the nearest level below and above.
- **1.236 is not listed for C = A:** the engine has no such ratio (`WAVE_C_RATIOS` is 0.618, 1 and 1.618). Adding one
  belongs to the engine.
- **In the app** the block sits in the active stage's card and details, and "What is in this zone?" asks only when pressed,
  there and under each stage of the form.

## 2026-12-25 · The command palette's list loads when it is first opened

- **Why:** the entry script was at 297 kB of its 300 kB budget. It is 289 kB now.
- **The dialog, the Ctrl/⌘ K listener and the search text stay in the entry** (`CommandPaletteHost`), so the palette
  opens at once, holds the focus and keeps what is typed while cmdk and the list load. `CommandDialog` moved to
  `ui/command-dialog.tsx`, apart from cmdk.
- **A failed load shows the reload offer in the dialog,** as the copilot panel does.
- **When the list arrives** the caret moves to the end of the text and an unfinished input-method composition is kept as
  typed; accepted, because it is one short load per page visit.
- **No prefetch:** the app has no idle-time loading, and one was not added for this.
- **Changes the loading work of UI·10,** where the palette on first use did not meet the speed rule; this is for the
  size budget, which is unchanged.

## 2026-12-25 · CI reserves the local database's ports and retries its start (#111)

- **Why:** the `e2e` job failed before any test with "address already in use" on 54322. The ports of
  `supabase/config.jsonc` lie in Linux's ephemeral range, so an outgoing connection of the runner can take one. This is
  the likely cause; the log does not name the holder.
- **What:** every job that starts the local database uses `.github/scripts/start-local-database.sh`, which reserves
  54320-54329 on the runner and tries three times, printing the sockets on those ports after each failure.
- **Not chosen:** other port numbers, which would change every developer's setup. A port added outside the range must be
  added to the script.

## 2026-12-25 · News headlines, part 1b: showing them (#114)

- **A drawer tab and `/news`, no header item:** the header is full at 1280 px. The drawer (now "Gaps, plans and news") leads
  to the screen on desktop, the icon rail on a tablet, the top of the market sheet on a phone (below the watchlist nobody would find it), and the
  search palette everywhere.
- **Asked again every minute,** and on return to the tab, with no live event: headlines do not go to the notification
  tray. With more pages loaded it asks further apart, so that it stays about a request a minute.
- **Context, not a signal,** says the screen and the tab. Topics are words in a neutral badge, with no colour.
- **A time says what it is.** An entry that was live shows when it was received. One that was not shows the published time
  ("Published"), or, without an earlier one, "First read", with "Not received live" in both cases. An edited entry keeps its
  place and says when the edit was seen ("Edit seen"), which may be long after it was made; earlier wordings are not
  shown. Its published time is the first version's, like its other times.
- **Silent and refused sources are named** above the list, in the drawer too, also when the list is empty.
- **Times are compared with the server's clock** (`as_of`), so a member's wrong clock changes no note or day.
- **A source read at a future time is "not reading":** the worker's clock was ahead, and the source is not asked again
  until its next try, which is as far ahead.

## 2026-12-25 · Trend filter, part 2: chart strip, plan line and size hint (#112)

- **The strip is on by default,** on 1d and 1w Bitcoin charts, with a switch in the chart overlays. The switch hides the
  strip only; the badge stays. Not in the grid or replay.
- **Three heights:** flat (size limit 0), full (score 1) and half (anything between). It shows the score, not the size
  limit, and height as well as colour carries it.
- **A daily bar shows what was known when it opened;** a weekly bar what was in force at its last day. Nothing is drawn
  past the newest bar.
- **Release names are drawn above the strip,** which keeps the bottom edge of the price pane
  (`features/chart/overlays/bottomBand.ts`); a later layer of marks starts above it too.
- **In the free space under the candles,** not a pane of its own: the price scale keeps 8% there.
- **The past is as computed now, not as shown then,** so the plan line says the filter "is flat for the day this plan was
  made" and claims nothing about what it showed. Only long plans that have not ended get it (proposed, armed, taken,
  as for the release line); none when the day is before the history, or a day or more past its newest close, when that
  day's state is not stored yet.
- **The size hint shows today's limit** next to the plan's share of the equity, on proposed and armed longs. Hidden when
  the filter is out of date or a refresh failed.
- **The history is asked again every five minutes,** as the state is: a new day does not send an event unless the limit
  changed.
- **Worked out in the web app** from the history endpoint: the plan, its API and its alerts are unchanged.

## 2026-12-25 · Market context, part 1: the release calendar (#113)

- **Context, never a signal.** No count, plan, likelihood, size or back-test reads it.
- **Two parts:** the calendar first, then crowd positioning and implied volatility.
- **No dashboard screen exists,** so the card is in the market panel (rail, side panel, phone sheet) with a chip in the
  chart's legend.
- **Official pages only:** the Federal Reserve's meeting calendar (statements at 14:00) and the BLS schedules (at the
  time they print), New York time through the system's zone data, stored as UTC.
- **Read weekly.** A refused page is asked again after a week, another failure after a day. A failure changes nothing
  stored.
- **We do not pose as a browser.** BLS answered HTTP 403 to the machine used for planning, but the production worker
  read all three pages on 2026-12-25 without a contact address. When a site refuses, its saved page is loaded with
  `swellchart-data releases load`; `CALENDAR_CONTACT_EMAIL` can be set to give BLS the contact it asks for. No date
  list from another site is built in.
- **A page replaces the future dates of the years it lists,** so moved and cancelled releases go. Past ones stay.
- **A page that is not understood stores nothing** (`changed`): a Fed year heading in another form or more than 12
  meetings in a year or meeting days that cannot be read, a time among the BLS rows that is not a row we understand, a
  BLS page whose heading names another release. A dated time before or after the rows that is not a row is refused by
  `load` and only warned about by the worker: a sentence on the live page must not stop the weekly update. A BLS date
  without a time is warned about by both. Only a notation vote, a cancelled or an unscheduled meeting is left out. A read that would remove, in total or in any one
  year, at least two more coming dates than it adds is not stored either; `load --allow-removals` stores it. A saved
  page without a coming date is refused.
- **May be out of date** when an event was never read, has no future date, or was last read over 45 days ago
  (`context.calendar_max_age_days`). Dates from a saved page are not read again by themselves, so theirs is: fewer
  than 45 days of coming dates, or loaded over 200 days ago.
- **Where the note is seen:** the Context card is first in the market panel, and the chart's chip says the calendar
  may be out of date when no release is within a day.
- **Warning window** 2 hours before to 1 hour after (`context.warn_*`, shared). Starting values, not measured.
- **"Was due", not "came out":** the app knows the schedule only.
- **The plan line is worked out in the app,** from the server's time; stored plans are unchanged. Alerts get the line
  when they are made, with the time of day, so a held alert stays true.
- **Which alerts carry it:** those about the market or an open position; not feed, key, sync, test and brief messages.
  Trend filter alerts (#112) do not either: they come from a daily close, long before a release of that day.
- **Heads-up off by default, 60 minutes, per user,** once per release (unique index), none in quiet hours; one held
  back by quiet hours is sent after they end if the release is still ahead.
- **Daily brief:** the next 24 hours, not the calendar day. The model does not see it.
- **Marks** on 15m to 1d, not 1w; three or more are hidden when closer than 32 px on average; per browser, on by default.
- **The alert type is added to the list in the database,** not written out, because two changes add one at the same
  time.
- **Where the code sits:** what the brief says about releases (`BriefReleases`) is in `releases/model.py`, so the
  brief's text stays free of I/O.

## 2026-12-25 · Trend filter, part 1: score, size limit, badge and alert (#112)

- **Risk control, not a signal.** One size limit for the long side, from 0 to 100% of the account without leverage. It
  changes no count, plan, size, likelihood or backtest, and says nothing about shorts.
- **Bitstamp's daily candle is now fetched every day.** This replaces "Bitstamp is backfill-only" (2026-12-21) for the
  daily bars only: a worker job reads the missing days from 00:01:30 UTC and tries again every 5 minutes. The first
  history still comes from `swellchart-data backfill`. New days do not reach the wave series, which reads Bitstamp only
  before Binance's first bar.
- **A worker job, not a pipeline step,** because the backtest runs the pipeline's steps.
- **Look-backs count stored daily candles,** not calendar days. The two differ only if a day is missing.
- **An equal close gives no vote.** Three up and one equal is a score of 0.75. Without equal closes the score is 0, 0.5
  or 1.
- **No price movement at all (volatility 0) gives a limit of 0.**
- **The whole history is computed again when a candle, its history or a setting changed,** and only rows that differ are
  written. The no-flicker rule depends on the days before, so a part would not be enough. The job notices a new or
  rewritten newest candle, the series' data version and the settings; it also computes once at every worker start.
- **The history is as computed now, not as shown then.** A new setting or a corrected candle rewrites past days' values,
  so part 2 must word its plan line as "is flat as computed now for that day", not "was shown as flat then".
- **Before 161 daily candles exist** there are no rows; the badge says "not ready".
- **Where the badge is:** by the chart header on every Bitcoin chart, and at the top of Plans, where sizes are read. The
  app has no dashboard. Without an answer from the API it shows nothing.
- **Out of date** when the newest daily close is over a day and two hours old: the last value stays, with its date.
- **An alert for every change of the published limit,** at most one a day, to the followers of the BTC wave series or the
  plan instrument. One switch (`alerts.trend_filter`), on by default, held in quiet hours. No alert for the first fill,
  or when the newest stored day is computed again (a changed setting, a corrected candle). A setting changed after the
  last run before midnight is announced with the new day, as if the market had moved.
- **After days without data** one alert compares the newest value with the last one stored.
- **The four numbers are shared settings; the switch is personal.** The backtest service must be redeployed before a new
  run, as after every new setting. Settings hash and calibration are not affected.
- **The history endpoint answers in runs of equal score and limit.** The daily volatility stays in the table.
- **Deploy order:** the migration before the worker and the API.

## 2026-12-25 · News headlines, part 1: collecting (#114)

- **Context, never a signal.** Headlines change no count, plan, likelihood or backtest, and carry no good or bad label.
- **Stored:** headline, source, link, times and at most 300 characters of the summary the feed itself gives. Never article text.
  Every headline is kept, also those the rules call not relevant, so that better rules can be tried on them later.
- **Sources,** each free, offered as a feed, and there for a reason: CoinDesk (main crypto news; it offers its feed for
  headlines with links), The Defiant (hacks, Ether, ETFs; its terms allow headlines and links with attribution), the Federal
  Reserve (statements and minutes), the BEA (PCE inflation, GDP), the SEC and the CFTC (official rules), Coinbase's status
  page (outages of the largest US exchange). The SEC asks automated tools to keep requests few and does not let unclassified
  bots crawl its site; reading the one feed it publishes, every ten minutes, is not crawling, and a refusal is respected.
- **Rule for a source:** its terms must allow this use, or it stays out. A site that refuses automated clients is left alone:
  no other User-Agent, no mirror, no scraping.
- **Looked at and left out.** Terms do not allow it: Cointelegraph, The Block, Decrypt, Bitcoin Magazine, BeInCrypto,
  CryptoPotato, Protos, CNBC. Terms unclear, so out until the provider agrees: investingLive (US data within seconds, the
  most useful of these), Tree News (no terms found; mostly posts from X and other sites' headlines, and social media is not
  wanted here), FXStreet. Refuses automated clients: CryptoSlate, the BLS. Not useful: Blockworks (its feed stopped in
  January 2026), DL News (gaps of up to two weeks), Crypto Briefing (feed being retired), Bybit's announcements (nearly all
  promotions), Binance and the US Treasury (no working feed found).
- **Known gap:** no source gives CPI and jobs figures within seconds.
- **Three times.** `published_at` is what the feed says, in UTC, never corrected. `received_at` is when the worker had read
  the answer, set once. `seen_after` is the read before: the headline appeared in our copy of the feed between the two. A
  site's cache can add minutes to that. When in doubt, a time is stored as unknown and a row as not live.
- **A time is read only when it is certain,** and only with its zone written out: an offset (`±hhmm`, `±hh:mm`, also
  `-0000`), `Z`, `GMT`, `UTC`, `UT` and the US zone names. Anything else (no zone, `CET`, `GMT+2`, a zone in brackets, a
  date without a clock time, a two-digit year, a weekday that is not the date's) is stored as no time. A zone is taken as
  written, so `EST` in July is five hours behind UTC.
- **`live` means seen as it came out.** It is true only when the good read before was at most three polling intervals
  earlier (15 minutes for most sources, 30 for the SEC, 90 for the CFTC), and, for a first version with a time, when that
  time is less than an hour before the read before. **Guaranteed:** a first read of a source is never live; nor is what is
  found after a longer pause; a live first version with a time was published less than an hour plus three intervals before
  it was received. **Not guaranteed:** an item without a time is live when it was only missing from our previous copy,
  however old it is; an edit has no time of its own, so a change made during an outage is live if the first answer after
  it still shows the old title; a stale or different copy (a cache, a second worker) can make something that recent, or
  such an edit, look new. An item that a publisher adds late or back-dates is not live. A version 1 that is not live is
  listed at its published time (never later than `received_at`); a later version is listed when it was received. Only live
  rows get a mark, alert or brief line, and a study should use them only.
- **An answer received before the last saved read is not stored,** so that a second worker during a deploy cannot save an
  older copy as an edit. `read_at` never goes back. A clock that is set back stores nothing until it has caught up,
  and `received_at` is only as good as the worker's clock.
- **An edited headline is a new version beside the first,** compared with the latest one, so A, B, A is three versions. At
  most 20 per item (a site serving two cached copies in turn stops there, logged once). Only a changed title counts. An edit
  seen between two normal reads is live however old the article is, with its own `received_at`; `version` tells edits apart.
- **What is received is frozen, what is derived is not.** The database refuses a change to source, key, version, title,
  summary, link, the three times, `live` and `listed_at`. `about` and `topic` may be recomputed:
  `swellchart-data news relabel` applies today's rules to the stored labels, in batches, and `--dry-run` shows them first.
- **No grouping across sources, on purpose.** Each item of each source, with its versions, is one entry. With two
  commercial sources there is little to group, and a wrong join does harm: it puts later, even opposite, news under an
  earlier headline, and rules on shared title words kept joining different stories. Grouping can be added later as a
  layer computed from what is stored; nothing has to be collected differently for it.
- **Relevance and topic** come from the word lists in `news/topics.py`, on the title alone. Every Coinbase status incident
  is a hack or outage about crypto; announced maintenance is listed under exchanges, and counts only when it names the
  exchange itself or its trading. US releases (CPI, PPI, core PCE, payrolls) count without "US" unless another country is
  named, as does what names the Fed chair. CPI and PPI also do not count before a few words that make them a company's
  name. The Fed's contests, education and staff news do not count. Starting values.
- **No new dependency:** the standard library's XML parser, with every document type and entity declaration refused.
- **A description over 600 characters from a commercial site is not stored,** not even cut: it may be the article. The
  same when it reaches the 20,000 raw characters that are read of a field.
- **Items left out** (no title, or no link of the source's own) are counted in the log, as a warning when the share changes and is over a
  third of the feed.
- **CSV export** puts an apostrophe before a text a spreadsheet would run as a formula; Parquet keeps the exact text.
- **Links** must be plain http(s) on the source's own site, with a host name in ASCII (a browser may read other characters
  as another host).
- **Reading:** every 5 to 30 minutes, conditional requests, 20 seconds and 2 MB at most, redirects not followed, a
  User-Agent that says nothing about who runs it. The 20 seconds cover the whole request, headers included, except the name lookup,
  which only the system resolver limits. After a failure the wait doubles, up to an hour, or a day when refused; after a database error the job keeps that wait in memory.
- **A silent source is shown in the app** (`GET /news` and `news status` say it too) when nothing new came for
  2 days (crypto sites), 10 (Coinbase status), 14 (SEC), 21 (Fed, CFTC) or 35 (BEA), or when it could not be read for an
  hour (longer for a source read rarely: three of its intervals). The numbers come from the gaps seen in each feed.
- **Size:** about 65 headlines a day, 26,000 rows and under 30 MB a year with indexes (an estimate). Kept without an end date.
- **Sources and rules are code, not settings:** a shared setting is stored with each backtest and needs a new backtest
  service.
- **Test feeds are written by hand** in the shape of the real ones, with invented headlines.
- **Deploy order:** the migration before or right after the worker. Until then the job logs an error each minute, asks no
  site and stores nothing.

## 2026-12-25 · Road maps, part 2: Telegram alerts (#105)

- **Three alert types, one switch** (`alerts.road_map`, on by default): zone reached, stage done (the last stage says
  the whole map is done) and cancelled. Only the map's owner gets them. Changes made by hand are not sent.
- **Not urgent:** held in quiet hours. A map follows a plan of years, so a night's wait costs nothing.
- **Through the alert engine,** from the `road_map` event alone: its payload holds all the text needs. Bars read hours
  late (CME) say so, as other alerts do.
- **Once per transition, also in the database:** the key names map, stage, kind and visit, and the unique index
  `alert_road_map_once_idx` allows each once per member, whatever the repeat window says.
- **A refused alert write is logged by the error's kind and the constraint or column it names** (every alert type:
  events, gap proximity and the daily brief), never its detail: that can quote the row, with the alert's text. Its
  first message line is added only for schema errors (SQLSTATE class 42), which name objects and not values.
- **Deploy order:** the migration before the worker. Without it a road map alert cannot be stored; it is retried until
  its event is an hour old, then dropped.

## 2026-12-25 · Counts move on when their wave has ended (#104, part 1)

- **Stale counts led because the finished ones were thrown away.** A complete count was dropped one pivot after the one that
  closed it, so after the first bounce only readings with a giant last wave were left. Complete counts now stay in the
  beam while price is between their start and their end, motive ones (impulses, diagonals) and corrective ones each with
  `pattern_beam_width` places of their own, so neither crowds the other out.
- **When a wave has ended:** price took back `waves.move_on_retrace` of a motive wave or 78.6% of a corrective one, or made
  three legs of the count's own swing level without a new extreme. Once 78.6% of the move against it is recovered, it has
  not. "Recovered" is read where the latest leg ends, not at the best bounce since: a bounce that failed does not count
  (#106 review). The same reading ends a finished count's correction.
- **Young waves never end:** an impulse's or a diagonal's (leading or ending) wave 3 or 5, and a zigzag's or a flat's wave C, before
  they pass the end of wave 1, 3 or A. This includes a running flat's C, which by definition may never pass it.
- **Only a valid finished reading replaces a count.** It keeps its own score. Without one the count stays, with the soft
  invalidation penalty (once). The finished reading is checked against the rules itself, and put back when the beam had
  cut it. An ended count without one at its own swing level also gives way to a finished reading of the same points from
  the other level (within a bar and a tick); a count that has not ended on its own scale competes by score.
- **A finished impulse or diagonal reads "complete, correction in progress"** and gets targets: retracements of the whole
  pattern, wave 4's span, and C against A once a bounce of 38.2–78.6% is confirmed. Its status stays `completed`.
- **A wave 2 or 4 in progress** gets C against its own A, measured from where that wave starts, and wave 4 the span of
  subwave 4 of wave 3. Inside waves 2 and 4 the floor is exclusive: price touching it has already ended the count by
  the hard rules.
- **Zones already passed when a count moves on raise no alert.** Otherwise a dozen counts moving on together would send one
  each. A correction's zone that is reached later alerts like any other.
- **A correction's zone decides nothing in the backtest's tally of counts.** Its event is marked, so the target a count was
  shown with is not counted as reached by a zone on the other side. A count stored as finished while that target is
  still open is judged on by price against the level and targets it last had in progress; the finished count's own events
  decide nothing about it. The same holds for a count that goes on to a later wave under its id (wave 3 ends, wave 4 is in
  progress): it stays judged by the level and targets of the wave it was shown in, so a later wave's zone is not counted
  as the shown target, nor its level as a break. With the setting off the tally is as before (#106 re-check).
- **Off by default, and off means unchanged:** same rows, same settings hash, so no restart and no stale calibration.
- **No extra search is triggered.** A count moves on at the next search, at the latest at the daily restart.
- **How it is judged** was fixed before any result: turns of 2017-12 to 2022-11, data to 2024-12-01, values 0.236 and 0.382
  only. A value passes when it at least halves the median weeks until the leading 1d and 1w counts name the turn, delays no
  turn by more than 4 weeks, and keeps both the share of false calls and of first targets reached within 10 points. A
  value exactly at a limit passes (float rounding does not decide it).
- **Known limit:** complete zigzags and flats live longer too, so the planner can see more end-of-correction setups. The
  planner is unchanged; the full replay measures the effect.

## 2026-12-25 · A time between two bars is drawn between them (#108)

- **One conversion** (`features/chart/logicalToX.ts`) for the plan, wave, gap and road map layers: the library's
  `logicalToCoordinate` answers 0 for a fraction, so the x is interpolated between the two whole indexes around it.
- **Between, not snapped:** a 1h time on a 4h chart sits partway into its bar, as on a road map. A time on a bar is drawn
  where it was.

## 2026-12-25 · Road maps, part 1: stages, state and chart (#105)

- **Three parts:** this one stores, follows and draws road maps; Telegram alerts and the comparison with the engine come next.
- **State from closed 1m bars, spikes left out.** A stage is reached when price touches the near edge of its zone, so a gap through the zone counts. It is
  done when a minute closes 10% back from the extreme and outside the zone; for an open-ended zone 10% is enough. 10% is the default of each road map
  (`ROAD_MAP_REVERSAL`), can be changed per map, and is a starting value, not a measured one.
- **Cancel levels:** a stage up is cancelled below the previous stage's low, a stage down above its high, taking the price really reached when that is further.
  A typed level wins on its side. Overshooting a zone cancels nothing unless a level is typed there. The first stage has no default. In one bar, cancel wins.
- **Dates never change the state.** They place the boxes and give "later than planned".
- **Stages alternate up and down** and each zone lies beyond the previous one, else "reverses towards the next stage" means nothing.
- **Exactly once:** the state, the last bar looked at and the event are written in one transaction on a locked row. A bar filled in later, behind that point, is not looked at again.
- **Its own worker job, not a pipeline step:** the backtester runs the pipeline, and a road map is personal. It runs without a Telegram token too.
  A map that fails is left for the next run, so none of its bars are skipped; the log names the map's id and the error's type only.
- **Marking done, stepping back and following again are one call** that names the stage to be active, so sending it twice changes nothing more. An edit restarts
  the active stage only when its direction, zone or cancel levels changed. Only an edit raises the revision; a stage change does not.
- **Limits:** 12 stages a map, 20 maps a member.
- **Drawn on its own market only,** on 4h, 1d and 1w; other charts of the coin show a chip. Not in the grid or in replay, as plans are not.
  A done or cancelled map is drawn only when selected, and nothing on it is highlighted.
- **The chart does not zoom out by itself.** Far zones would flatten the candles, so an edge mark points to the active zone and "Whole map" shows everything, on the weekly chart when the others cannot hold it.
- **Log price scale:** a switch for every chart, off by default and kept per browser. On a linear scale 2,700–3,300 next to 126,000 is a thin line; it is drawn at least 4 px high.

## 2026-12-24 · A half-written journal entry survives a turned phone (#101)

- **The entry is kept in memory, one per plan** (`stores/journalDrafts.ts`): action, price, notes, the far price asked about,
  the key and the state of the request. Never in browser storage: a reload loses it, as before.
- **It goes when** it is saved, cancelled (Cancel, Escape, the action's own button), replaced by another action or the dismiss
  question, or when the member signs out or another signs in. Closing the sheet or panel is no cancel.
- **The form comes back open, with its values, and does not take the focus.** The sheet stays closed after a turn. The list
  and the inspector show the same entry when both show the plan.
- **Two cards of one plan:** normally one announces a failure or the far-price question, the one that sent or asked; the
  other shows the same words as plain text. A new entry, opened on either, takes the other's "Saved" line away. Known limits:
  closing and reopening the inspector during a request can make two announce, and a request sent from the list with the
  phone's sheet opened over it is shown there as plain text.
- **The focus stays where the member is.** The Plans list moves it to its heading only when its own card ended the form or
  held the focus, not for a form ended in the inspector or the phone's sheet. A card that loses its form with the focus in
  it puts the focus on a button, or on the "Saved" line when the new status takes the button away; a card that leaves the
  list with the focus in it hands it to the heading.
- **A plan that changed meanwhile does not remove it**, not even one that is closed now: that is also what a lost answer
  looks like, and the same key then returns the stored plan. A line says what changed. The question about a far price is
  worked out again from the plan's current entry.
- **The key lives with the entry**, so saving again after a turn stores it once. A new key is made only when prices or notes
  differ from what was last sent. While a request runs the form comes back locked, and its answer reaches the entry although
  the card that sent it is gone; no "Saved" line shows then, the entry is in the journal.
  So that an entry cannot stay locked for good, a request's time limit also covers reading the session, which can hang on a
  token refresh (`lib/api.ts`).
- **Turning back returns to the screen with its query**: the exit form is only under the filters "Taken" and "All", which
  were lost.
- **Known limits:** after a turn, a plan that has left the filter meanwhile is not put back in the list; its entry waits under
  the plan's new filter. The New backtest form still loses its values when a phone is turned: it is prefilled, and nothing in
  it is written text.

## 2026-12-24 · Taps on the chart and forms that survive a resize (#97, #99)

- **A finger and a mouse are told apart by the press that led to the click** (`features/chart/clickTarget.ts`). A mouse goes
  by the library's hover information, as before. A finger ignores it, since a tap moves no crosshair and a long press leaves
  the old object behind, and asks each overlay's own hit test with a 16 px reach.
- **One shape reacts to a tap:** a label or pill (top layer) right under the finger, else a line (hit priority 1), then a
  label or pill within reach, then a band (priority 0); then the nearest, then position, plan, wave count, CME gap, FVG.
  Lines alone first would give about one tap in ten on a wave pill to another count's line.
- **The tap that removes a crosshair opens nothing.** The library reports the removal before the click. A tap that leaves
  a crosshair up counts: one in another pane or on another chart of the grid, or beside a resting mouse's crosshair.
- **"Card" means what is drawn by the finger.** A tap that reaches anything else, or nothing, closes the position card. The
  inspector, side panel and phone sheet keep their selection: closing them on an empty tap would take the selected plan off
  the chart.
- **A pinch is no tap**, though the library reports one when the first finger stays put.
- **Label widths are measured again when the web font arrives**, and a gap label's when it is placed, not when it is drawn.
  Measured with the fallback font, pills and plates could stay too wide or narrow, and screenshots came out two ways.
- **Settings are one tree for every width:** only the list and the header around the section differ, so crossing 768 px
  keeps unsaved values, errors, the analysis tab and the Bybit key fields. On a phone `/settings` is still the list.
- **A phone turned on the settings stays there**, with its bars. This is a deliberate exception to the spec's "turning to
  landscape opens a full-screen chart": switching would unmount the forms, the Bybit key fields among them. Another screen
  opened from the turned settings is replaced by the chart, as if the phone had been turned there.
- **Left as it is:** the gap ledger's "show more" count is lost when the width crosses 768 or 1280 px, or a phone is turned:
  the details sit in three containers. The copilot's draft is kept, and since #101 a half-written journal entry.

## 2026-12-24 · Plan limits on the engine's own scale (#93)

- **No plan could ever be made.** The likelihood is a share among about 20 close counts, so an average one has 5% and the
  highest at first showing from 2018 to 2024 was 16.4%. The filter asked for 35%, and for one opposing count above 50%.
- **The limits changed, not the temperature.** The likelihood does not predict results (63% reach the target whatever its
  value). A sharper scale would only look more certain, and would change every stored likelihood and the calibration.
- **Minimum relative likelihood 5%.** The best count always has at least that, so the limit can always be met. It drops only
  shown counts well behind the leader. Stored values stay. `test_plan_limits.py` fails when a default can't be met.
- **Opposing is a share.** The likelihood of the parent timeframe's counts whose next move is against the plan is added up; above
  50% the plan is counter-trend. This departs from the spec's single scenario, which could never hold 50%. The 50% is the
  spec's own number, "more than half" on this scale; the results do not choose it. Of the 86 plans of 2018–2024 (before the
  one-per-trade rule) 24, 22, 12, 9, 5 and 14 had a share of 0–15%, 15–35%, 35–50%, 50–65%, 65–85% and 85–100%, so moving
  the limit does change which plans are made. Only 13 of them closed: too few for a verdict. Counter-trend plans stay off by
  default.
- **One plan per trade.** Neighbouring counts proposed the same trade up to four times. A plan is not made when the member
  has one on the same instrument and timeframe, with the same side and entry kind, and entry and stop within a quarter of
  the smaller stop distance. The setup's name does not count: one count's end of a correction can be the same order as
  another's wave 3. When two counts of one bar offer it, the better ranked one gets the plan. Triangle thrusts keep their
  own rule, by the B–D line.
  - A taken plan blocks for as long as it is taken.
  - A closed plan does not block when its journal's exit price is at or beyond its stop, or within 0.05% of it, the
    tolerance within which the plan card calls a stop the same (`lifecycle.STOP_TOLERANCE`; long: at or below stop × 1.0005,
    short: at or above stop × 0.9995). The exit of a match with the account's fills comes before one typed by hand, then
    the newest. An exit better than that counts as another way out.
  - Any other plan, closed another way or not at all, blocks for twice its waiting time. One that ended because its count
    went away does not block.
  - The same count's own plan of the same setup blocks both entry kinds until it expires. A closed, dismissed or taken
    plan never does, so it blocks for good; after an expiry only the other entry kind is free.
- **The backtest differs here.** It takes no plans, and it simulates them only after the replay, so a filled trade that is
  still open after twice the waiting time can be planned a second time there. Knowing that during the replay would mean
  following every order on the 1m bars while replaying: not done.
- **End of correction has a limit entry**, at 0.618 of lower-degree wave 1. The stop order beyond that wave risks more than its first
  target pays, on the linear scale always, so the setup could never pass there. The limit is unproven until the next backtest.
- **Known limits, unchanged for lack of evidence:** the wave 3 stop entry and most wave 5 setups cannot reach 2.0 to the
  first target; setups come from the five best counts, though the fifth and sixth often tie; most unfilled orders wait all
  20 bars.
- **Refused setups are counted** in the planner's log line and in the report (version 3), so a filter that stops everything is seen.
- **Report groups** are 5, 6, 7, 8, 10 and 15%; likelihood against outcome uses groups of 2%. Older reports keep theirs.
- **Engine 0.5.0:** counts are the same, beams restart once. The 0.4.1 run can be read but no longer fitted, and it holds no
  plans. The backtest service has to be deployed by hand before a new run.
- **What would change this:** at least 30 closed plans on both sides of a limit, a difference in mean R above two
  standard errors, and the same sign in 2018–2021 and 2022–2024. The test years 2025 and 2026 were not used.

In the web app:

- **The empty Open list says why**, from what is already served: no market with plans followed, a minimum above every current
  count, or else waiting, with the member's own filters. A minimum up to one count in `waves.stored_per_timeframe` (the
  default) is met by the best count, so the counts are not asked for. Only the title shows while the settings and the
  followed list are read, so that no text or button changes under the pointer. No state tells a member who follows to
  follow, unless the shared settings or the followed list could not be read. No new route.
- **The hint under the minimum says how many of 100 counts had it when first shown**, from the 840 counts of 2018 to 2024. The planner reads the likelihood when a setup appears, by which time it can be higher, so it promises nothing.
  The table is fixed in the web app; a new scoring or temperature has to replace it.
- **The likelihood axis ends at 20, 50 or 100%**, whichever first holds the groups and the curve.
- **The report lists what became of the setups** by plan filter. Stop reasons are one line, and so are sizing's refusals.
  A reason the web does not know is "Another reason".

## 2026-12-24 · Bybit in the web app, part 3: positions, warnings and equity source (#37)

- **Position lines only on the position's own market.** Spot and CME charts of the same coin show a chip instead: a wick there
  does not mean that the stop was hit.
- **They do not move the price scale**, so a line can be outside the view; its facts are in the chart summary and on the account
  screen.
- **Every stop and take-profit is drawn**, partial ones with their size. A trailing stop is a distance, so it is named, not drawn.
- **Old positions stay on the chart in grey with the time they were read.** Hiding them would look like "no position".
- **A position is dated by the read that brought it**, on the chart as on the plan card, not by the account's last full sync.
- **A tap reaches a line from further than a pointer** (16 px). The chart library gives a tap no hover information, or what a
  long press left behind, so for a finger the lines are looked for where it was; a mouse goes by the hover. A drag or the wheel
  closes the card.
- **A card says what is left to close when the price gets there**: the exits reached before it have closed their part.
- **Labels without room make way for "+N more"**, the entry and the liquidation price last, and the exits reached first stay
  longest. No label overlaps another.
- **Axis tags are short:** in hedge mode the side stands in place of "Bybit", and only the entry's tag says "(old)". The axis
  is as wide as its longest tag.
- **The switch for positions shows only while an account is connected**, and has no shortcut.
- **Not in the grid or in replay**, like plans: a position is about now.
- **A plan card says "no open position" only when that is known:** the account is connected, read in full and not old, no trade
  waits for an answer, and no position is open on the plan's instrument and side. The API gives no position to a plan of an
  earlier trade even while one is open on its instrument.
- **Warnings are sorted by what can cost most:** no full stop, auto-add margin, size, stop, margin mode, old figures, then the
  plan's own. The first three are red, but not on old figures.
- **Texts say what the member can check at Bybit**, never to buy, sell or change a position.
- **Risk on the margin reads "At least"**: it is what a liquidation takes at least. So do the banner's sums that contain one.
- **The equity source can be switched without a connection**, as the API allows; the panel says first that no plans are made then.
- **The portfolio banner shows a warning without equity too:** a loss without a limit does not depend on it. Figures from an old
  read say when they were read, in the short form of the banner as well.
- **The backtest form names Bybit's figure only when the account's own answer says its source is Bybit.** Until then it waits
  for one more read, and opens without a figure when that fails. A form on screen stays, with what was typed in it.
- **How old a figure is comes from the server's clock:** `as_of` of `GET /account` plus the time since that answer arrived. A
  device clock that is wrong, or a tab that was asleep, raises no false alarm. The account screen and the confirming of
  trades still use the device's clock.
- **A backtest started in the web app is recorded as sized "as given at the start".** The form always sends the equity, also when
  it was filled in from Bybit, so the run cannot say which account figure it was.

## 2026-12-24 · Load time and chart panning (v1 hardening, #34)

- **Measured first**, on the shared development server: main and the branch's builds taking turns under
  the shared lock, served over HTTP/2 as Vercel does. Median of 5. Timed in Chromium with the network
  and the processor really slowed (`e2e/load.spec.ts`; CPU 4x; "4G" is 9 Mbit/s and 170 ms, "slow 4G"
  Lighthouse's phone profile), nothing cached, to the frame that shows the thing:

  | Seconds, main → now              | 4G          | Slow 4G     |
  | -------------------------------- | ----------- | ----------- |
  | Signed out, `/sign-in`: the form | 1.45 → 1.46 | 4.00 → 4.05 |
  | Signed out, `/`: the form        | 1.36 → 1.39 | 3.79 → 3.55 |
  | Signed out, `/chart`: the form   | 1.74 → 1.59 | 4.81 → 4.65 |
  | Member's `/chart`: first paint   | 2.07 → 2.06 | 5.51 → 4.99 |
  | Member's `/chart`: largest paint | 2.87 → 2.06 | 6.62 → 4.99 |
  | Member's `/chart`: first candles | 3.37 → 3.29 | 7.33 → 6.23 |

  A signed-out visitor loads the same code as before, so those rows are not a gain. The largest paint
  of the chart is the instrument's name in the header, not the candles.

  Lighthouse 13.9.1, mobile, performance only, simulated throttling: the signed-in chart went from 55
  (54–62) to 74 (64–74), with LCP 4938 → 922 ms (two of the 5 runs: about 3.5 s; 922 ms is too low to
  be real for this much script); sign-in is 96
  (91–98) on both. With applied throttling sign-in scores 78 (77–79) on main and 77 (76–78) here, FCP
  4187 → 4262 ms.

- **Kept: the member and the instruments are asked for before the app renders** (`app/earlyData.ts`),
  under the hooks' own query options, so the screens use the answers. Only with a stored session that
  has passed the second factor and is not within 90 s of its end, and not on `/sign-in`: otherwise
  supabase-js would refresh it first, or there is nobody to ask for. A failed early request is asked
  again when its screen mounts, one request more than before, and ends in the same screens.
- **Kept: the chart mounts one paint after its skeleton.** With the instruments already answered,
  mounting it would hold a slow phone before anything showed. A tab opened in the background mounts its
  chart when it is first shown.
- **Tried and dropped: loading the signed-in shell on demand** (`RequireAuth` and `AppShell` as lazy
  routes). It took 108 kB of script off `/sign-in`, and was first kept on that page's figures alone.
  But the router loads every matched route's code before it renders, so a signed-out member who opens
  `/` or `/chart`, the usual way in (a bookmark, the installed app, an expired session), still
  downloaded the shell, as 42 files instead of 2, and got the form later: the review measured 4.0 →
  4.9 s on `/` and 5.2 → 5.4 s on `/chart` on slow 4G, against 4.1 → 3.3 s on `/sign-in`. The extra
  files also outnumbered what the service worker kept. What would change it: a sign-in way that does
  not pass through the shell's routes.
- **The other rule:** keep a change only for 2 points, or 150 ms of FCP or LCP, on a page, with no
  page that much worse. The command palette on first use, `LazyMotion`, a preload of the Inter font
  and a single chunk for the shell were tried on top of the lazy shell and did not meet it; they were
  not tried again without it.
- **Not tried: Realtime and Auth as separate Supabase packages.** The unused parts (PostgREST,
  storage, functions) are about a quarter of the client's 63 kB gzip, under 20 kB: about 0.1 s at
  1.6 Mbit/s, under the rule's 150 ms.
- **90 is not reached on the signed-in chart.** What is left is about 390 kB of script (the app, and
  the chart with Lightweight Charts), then the candles, which wait for both.
- **A size budget runs in CI** (`pnpm bundle:check`: 300 kB of entry scripts, a little above today's
  293.5 kB, and 21 kB of styles). Charts, the copilot's panel and Markdown stay out of the entry by
  `bundle.test.ts`. Lighthouse is not in CI, as its runs differ by more than the gains that count.
- **The service worker keeps 150 hashed files** (it kept 60, and a build has 87), so a member who opens
  every screen keeps a whole build. The file stored first is dropped first, so a stylesheet or font that
  kept its name over several deploys can be dropped; the next online load stores it again.
  `bundle:check` fails when a build outgrows the limit.
- **The hashed files get no cache header of their own.** A year and `immutable` in `vercel.json` was
  tried: the host sends a rule's headers on a 404 too, so a browser that asked for a file of another
  build would keep "not found" for a year, past a rollback to that build. The service worker already
  answers for the files it has.
- **Panning with every overlay: nothing changed.** CPU profile of a frame, 50,000 bars, all panes,
  software rendering in Docker, median of 3 rounds, ms a frame:

  |                           | Total | Browser and drawing | Chart library | Our code | React |
  | ------------------------- | ----- | ------------------- | ------------- | -------- | ----- |
  | Scripted pan, no overlays | 27.1  | 19.8                | 5.4           | 0.5      | 0.4   |
  | Scripted pan, all         | 31.5  | 21.7                | 6.5           | 2.0      | 0.3   |
  | Drag, no overlays         | 16.2  | 13.7                | 1.4           | 0.2      | 0.3   |
  | Drag, all                 | 25.9  | 22.1                | 2.0           | 1.2      | 0.5   |

  Most of a frame is the browser and software drawing, so by the plan's rule nothing was changed: not
  the crosshair's snapshots, the primitives' `updateAllViews` or hit testing. Our largest function is
  `controller.timeToLogical`, 0.7 ms of a scripted frame. Alone, the gap bands cost the most of the
  overlays.

- **`perf:chart` stays out of CI** and is run by hand before a chart change is merged. Its gates are
  unchanged.
- **The end-to-end run's browser no longer reaches the exchanges.** The chart opened their public price
  streams from it.
- **Not measured:** a real phone, and 4G. The steps are in `docs/definition-of-done.md`.

## 2026-12-24 · Bybit in the web app, part 2: confirming matches (#37)

- **Split in two.** Matches need only #36 part 1. Position lines, plan-card warnings and the equity source follow.
- **The member confirms what the dialog shows.** It works on a copy made when it opens and sends exactly the fills listed. A fill
  that arrives meanwhile is named, and joins only when the member includes it.
- **One dialog, four ways in:** the tray, the Plans screen, the plan card and the journal. The bell counts trades to confirm until
  they are answered; opening the tray does not clear them.
- **Orders can be left out, single fills cannot:** the rest of an order follows its first linked fill anyway (#36).
- **Choosing a plan that already holds fills of the trade keeps them:** its linked fills, as they were when it was chosen,
  are shown and sent, with averages over all. A plan offered for the trade that has a match has it in this trade, so the
  two can be joined. Fills only offered to that plan are not taken along.
- **One check decides what is sent** (`check` in `review/draft.ts`): why nothing may be sent, and every stored note, entry
  price and exit price that this request would replace or delete, on which plan. The dialog lists the one and obeys the
  other. A table test runs it over each state, choice and change made elsewhere.
- **Nothing written is replaced unseen.** Where both plans have notes, the field holds both, the chosen plan's first, if they
  fit. Stored prices move with a match whose fills all go to another plan, unless that plan has its own. A plan whose
  journal entry outlived its fills (a reconnect) starts from the stored prices. What was typed survives reading the list
  again, and "none of my plans" followed by "Change this".
- **The list of what is lost is seen before it is sent:** Enter in a field goes to the list, and a second Enter or the
  button sends. Only a save keeps the dialog open; reading the list again may be given up.
- **An answer given elsewhere blocks sending** until it is read: the trade stored for any plan, or taken back, since the
  dialog opened, or the stored prices or notes of this or the chosen plan's match changed. A save whose answer got lost is
  recognised in the list and said to have been saved.
- **Account events read the plans again too:** saving a match elsewhere can change a journal and send nothing else.
- **A plan closed by hand takes no fills** (the API's rule): the dialog says so and leaves only the other choices.
- **Prices are rounded to the market's decimals plus two** before they are shown, so the field shows what is saved. A changed
  plan or order works them out again unless the member typed one. Stored prices are kept while the match's own fills stay
  as they are, and a stored exit price also when no exit fill is listed.
- **Taking a match back is "None of my plans"**, the API's only way. The result page offers "Change this", which is the undo.
- **No second question for a price far from the entry**, unlike a journal entry by hand: a match can be changed later, and the
  fills' average stands beside the field.
- **`GET /matches` is not polled by the shell** (1-2 s for a busy account): account and plan events refresh it, and every minute
  while a list or the dialog is open. If it gets slow, refresh it on fills only. After a save the cached list holds the
  saved match until it is read again, so an answered trade is not offered twice.

## 2026-12-23 · Bybit equity, fees and positions in use (#36, part 2)

- **No fallback between equity sources.** With `bybit` and no usable figure there are no new plans, and sizing says why.
  `bybit` can be chosen without a connected account.
- **Old figures are used and named**, never silently. Equity and positions are old after 15 minutes, the fee tier after a
  day. There is no age at which the last known equity stops being used: the spec keeps it.

  | Use                       | When the sync is paused, failing or blocked                                                                   |
  | ------------------------- | ------------------------------------------------------------------------------------------------------------- |
  | New plans, `/sizing`      | last known equity, with `account_equity_old` on the plan, in the answer and in the Telegram alert             |
  | Backtest                  | last known equity; the run's `equity_source` and `equity_read_at` say which and from when                     |
  | Fee                       | last known tier; a warning after a day                                                                        |
  | Guard, plan-card warnings | last known positions, with their time in the text and `positions_old` / `position.old`                        |
  | Matches                   | still proposed; an exit only when the fills are complete past it; `stale` and `complete_to` say so            |
  | Copilot                   | `old` and the age beside each figure                                                                          |
  | Position alerts           | already paused after 11 minutes (#35)                                                                         |
  | Disconnected              | nothing left: no equity (no new plans) when the source is `bybit`; default fee; plans count by their own risk |

- **USDT and USDC count as USD** in what a position can lose.
- **A margin mode not known yet counts as isolated.** So after a replaced key is refused, the old positions of a
  cross-margin account are measured as isolated until a key is checked.
- **Known limit: a position measured by its margin can lose far more.** The stored margin is Bybit's `positionIM`, and
  margin added by hand may be missing. Long 0.1 at 95,000 with 10x, with enough margin added that no liquidation price
  is given, counts $950 and can lose about $9,500. The guard's warning then says "at least", `position.risk_basis` says
  `margin`, and the copilot is told to say "at least".
- **The size warning counts each stop for what it closes.** What the stops leave open is counted at the last one
  (`position.risk_usd` goes to the liquidation price or margin instead; with a full stop both are the same figure).
  Without any stop, each plan's quantity is counted at its own stop, the stops losing least first, and only what goes
  beyond their sum at this plan's stop. With several plans the nearest stop is compared and the plans' risks, as their
  cards show them, are added.
- **A taken plan of an earlier position is left out** of those sharing one: marked taken before Bybit's `openTime`, its
  order ended by then, and no fills linked. Its own card then shows no position, unless no other plan passes. A plan
  with any linked fill counts, so one whose exit is not confirmed can hide a too large position until it is. So can a
  trade closed without recording it while its plan's order window still runs (20 bars by default); a journal
  `fill_price` says the order no longer waits, which could narrow this. **Limit:** Bybit does not say whether adding to a position changes `openTime`.
  If it does, a plan from before the addition with no linked fills is left out, and the warning can then call a planned
  size too large, and compare a stop with this plan's alone, not the nearest; confirming its fills counts it again.
- **Positions are dated by the read that brought them** (`account.state_read_at`), not by the last whole sync.
- **The fee is the taker rate on both sides**, unless the member typed their own: a stop always pays taker, so the risk
  is not understated for limit entries. Typing exactly 0.05% cannot be told from the default, so the tier applies.
- **A backtest freezes equity and fee as plain numbers** when it is queued; a replay never reads the account.
- **A taken plan with confirmed fills counts through its position**, not its planned risk, and for nothing once the
  position is gone. Before the fills are confirmed both count.
- **Cross and portfolio margin without a full stop count as unlimited**, like auto-add margin: the whole account stands
  behind the position. The spec names only auto-add margin and says to skip liquidation comparisons.
- **Partial stops count for what they cover**; the rest goes to the liquidation price, then the margin.
- **A loss with no limit warns also without an equity figure**; without a limit problem the guard says nothing then.
- **The guard's old fields still mean plans only**; the totals with positions are new fields, for #37.
- **Plan-card warnings are worked out on reading**, for taken plans on the position's instrument and side. A stop within
  0.05% counts as equal, a risk up to 5% above the plan's as the same. A stop moved closer is named too, as "closer".
- **Unreadable stored settings count as the defaults** where a page only reads: the portfolio, plan cards and
  `GET /account`.
- **The copilot's account summary leaves out** the key's label and checks, the worker's addresses and the coin list.
- **For the screens of #37.** `GET /account` answers `as_of`, the server's time: ages are measured from it, not from the
  device's clock. A plan's `position.shared_with` names the other taken plans on the same position.
- **`GET /matches` marks the fills already linked** (`linked`): a fill linked to the match's plan, entries and exits by
  the same rule.
- **`GET /matches` lists what was said to belong to no plan** (`none`, one item per trade, newest 20), so that a match
  taken back or a wrong "none of my plans" can be corrected. An item is listed only when some plan could take its
  fills: taken or open over the trade's first fill (or its fills are gone), holding no linked opening fill, not
  dismissed and not closed by hand.

## 2026-12-23 · Bybit in the web app, part 1: connect, see the account, alert switches (#37)

- **Split in two.** Part 1 needs only #35, so the owner can connect in the app. Position lines, plan-card warnings, journal
  matches and the equity source follow after #36.
- **No new endpoint.** The screens use the five routes of #35.
- **The secret leaves the page before it is sent.** The form's inputs are not in React state, the request is not a TanStack
  mutation (its cache keeps the variables), and the secret field is emptied before the request starts. Cost: after any failure
  the secret must be pasted again. The field is a masked text field, not a password field, so the browser does not offer to
  store it. Its cost: the mask is for the eye only. A screen reader reads the pasted secret aloud, where a password field
  would give bullets. A password field would have the browser offer to keep the secret, and sync it, which is worse.
- **No key is asked for before the server's address is known**: it could not be bound, and an unbound key is refused and
  deleted.
- **"Bybit" is in the navigation only while an account is connected.** Members without one see nothing new outside Settings.
  `/account` always answers. On a phone the way in is the Settings list; the tab bar keeps its five places.
- **Unknown reasons have a sentence.** Texts per reason are one table in `features/account/statusText.ts`; a reason it does
  not know shows the sentence of its status. `relay_down` (#85) already has its sentence.
- **Old figures stay visible and say so**: after a failure, a stop or a new key the last figures stay, marked "Old", and
  an empty list says when it was last read. "Old" is what the server says (`stale`) **or** a last full read over 15 minutes
  ago by the page's own clock, so a server that stops answering cannot leave old figures looking current. A failed refresh
  replaces "Connected" with "The server cannot be reached". Before the first full sync no list is shown, because an empty
  one would say there are no positions; equity and fees show if they were read.
- **Today's limit: "Old" compares the server's time with the device's clock.** A clock that is off by minutes marks
  current figures as old, or (slow) makes old ones look newer. #36 part 2 adds the server's time to `GET /account`, and
  #37 part 2 measures on that.
- **A save that seems to fail is checked.** If `key_saved_at` has changed, the answer was lost and the key counts as
  saved. While the status cannot be read either, it is asked again after 2, 5 and 10 s.
- **A position with only a trailing stop "has no fixed stop"**, the words of its alert (#84).
- **Page refresh:** every 3 s while a new key is checked, every 15 s after 3 minutes, else every minute while the page is
  open. Live events refresh sooner.
- **Only the newest page of fills is read again.** A stored fill does not change (its plan link is not shown yet), so it is
  laid over the fills held. If they share none, only the newest page stays: there could be a hole between. "Show older
  fills" is a request of its own, so a refresh cannot cancel it. When #36 shows the plan link, this has to be looked at.
  Known hole: a fill Bybit lists late and that sorts below the newest 50 reaches an open page only on reload. Rare.
- **Account events are not in the notification tray.** Every fill and position change is one; those that matter arrive as
  alerts.
- **Five alert switches** in `alerts`: sync failing, margin mode, position without a stop, the same on other markets (off by
  default), near liquidation. A refused key and an expiring key are always alerted. Near liquidation ignores quiet hours, but
  can be turned off.
- **Account alerts link to the account screen or to Settings › Bybit connection**, no longer to the chart, which does not
  show positions yet.
- **A backtest service from before this change refuses new runs**, because a run stores all of a member's settings and it
  does not know the new ones. Redeploy it before starting a run.

## 2026-12-23 · Bybit through a relay with a fixed address (#85)

- **A server the owner already has, instead of Railway Pro.** With `BYBIT_RELAY_*` set, the worker reaches Bybit for
  members' accounts only through an SSH tunnel to it. Market data and alerts go out directly. Unset: directly, as before.
- **The relay sees nothing.** TLS runs from the worker to Bybit, with the normal certificate and name checks. No Bybit
  key, sealing key or database access is on the relay. What it could do is cut the connection.
- **The OpenSSH client, supervised by one thread,** not a Python SSH library: its record, its keepalive and pinning, and
  it does not share Python's interpreter lock with the wave search. Cost: a few MB in the image.
- **Unix sockets, one per Bybit host.** The URL keeps Bybit's name, so the allow-list and the certificate check are
  unchanged, and a client on a unix socket cannot open a direct connection.
- **Never another way out.** Only `account/route.py` opens connections, and a test fails when another module does.
  Incomplete relay settings switch the sync off; they never mean "direct".
- **A second SSH service on the relay,** with its own port and config. `stream.bybit.com` has IPv6 addresses, the key is
  bound to an IPv4 one, and `sshd` takes the address family of forwarded connections only from a global setting. It also
  leaves the server's normal SSH untouched.
- **`AllowStreamLocalForwarding no` beside `permitopen`.** Without targets listed, the key could reach a unix socket on
  that server (a database's, for example). OpenSSH 9.2, 9.6 and 10.2 also refuse unix paths while `permitopen` names
  targets, but its documentation does not say so. The service also has no sessions and no remote forwarding. Tests run
  the README's config against a real `sshd`.
- **The unit has its own `/run`** (review of #88). `/run/sshd` belongs to the normal `ssh.service`, which removes it when
  it stops, as an update of `openssh-server` on Ubuntu 24.04 does; the relay then reset every connection while
  `systemctl` said `active`. `Type=notify`, so that a service that cannot listen fails at once.
- **Limits on the open port:** `PerSourceMaxStartups 5`, `TasksMax=64`, `MemoryMax=128M`. They protect the owner's
  server from whoever holds the key or finds the port, and one address that never signs in cannot keep the worker out.
  They do not promise the worker a place: 40 connections with the relay's key, or five idle ones from each of 40
  addresses, fill the 64 tasks, and a new tunnel then fails with `it cannot be reached` (the server's log says
  `fork: Resource temporarily unavailable`). A tunnel that is already up keeps working.
- **The unit starts `sshd` with `-E` into a pipe to the journal.** With `-e` (or neither), OpenSSH 9.6p1 of Ubuntu 24.04
  stops counting a connection before it has signed in, so `PerSourceMaxStartups` and `MaxStartups` do nothing: 63 of
  120 idle connections got in where `-E` let in 5. Measured in a container; Debian 12's 9.2p1 counts either way.
- **Its own reason, `relay_down`,** and so a migration, although the issue expected none: `bybit status` reads only the
  database. A tunnel that may not reach Bybit counts as down too.
- **Retries:** 1, 5, 15, 60 s; 5 minutes when the relay refuses the key, the host key is wrong or a target is forbidden.
  A dead connection is found within a minute.
- **The tunnel's key is in a 0600 file, in memory where possible,** from the start of `ssh` until it has signed in. `ssh`
  gets none of the worker's environment, and what it prints is not logged, only the cause it is read as.
- **Whoever controls the relay shares its address,** so binding narrows who could use a stolen key and proves nothing.
  Bybit's limits per address are shared too with anything else on that server that calls Bybit.

## 2026-12-23 · Bybit fills matched to plans (#36, part 1)

- **`fills_through` is held back during a catch-up** to the time of its first round, so the next walk starts one hour
  before that and reads what Bybit listed late. This closes the limit noted under #35 part 2.
- **A trade is one position from flat to flat**, rebuilt from the fills on every read. What was open before the first
  known fill comes from the live position and the fills themselves, so the history may start anywhere.
- **Entries are matched per order**, to the plan with the nearest entry price: two plans can share one Bybit position.
  A plan has at most one matched trade; a second one goes in by hand.
- **Nothing is stored until the member confirms.** A proposal is worked out again on every read. "None of my plans" is
  stored on the fills (`execution.no_plan`).
- **The member confirms the fills they saw.** `GET /matches` lists a match's entry and exit fills and `POST /matches`
  names them; exactly those are linked. This replaces the spec's `POST /executions/{id}/match`, whose one id left the
  server to work out the group again, with whatever had arrived since. Fills that come later show as `update`. Two
  orders can go to two plans. A match is moved or undone as a whole: all of its entry fills are named.
- **The rest of a partly filled order follows the member's decision** for that order within the trade: the same plan,
  whatever its window or price, or none.
- **The journal keeps the prices the member confirmed**, in one entry per match (`journal.from_fills`) that a changed
  match replaces. Fills go when the account is disconnected; the entry stays.
- **Taking a match back, or moving it, puts the plan back as it stood**: the journal entry keeps the status, reason and
  `status_changed_at` from before the match (`before_*`). An entry made by hand since then still counts. A plan that was
  open and whose time is over by then is `expired`, at the time it ran out (`expires_at`; for a proposed plan the end of
  its order, which a moving entry's line can bring earlier), so an undo never makes a plan live whose time is over; one still in time is judged by the worker at the next bar close. The plan event
  `reopened` sends no alert.
- **A plan that already has fills in a trade is changed only by naming at least one of them** (otherwise 409), so that
  choosing it from `other_plans` cannot silently drop what it holds. The fills of both orders are named together.
- **A plan with an exit entered by hand is offered nothing**, neither a new trade nor the rest of an order: confirming
  would be refused. A part of an order older than the plan does not follow it either.
- **A linked fill can always be taken back or moved** by its stored `trade_plan_id`, also when the history no longer
  makes a trade of it (a fill of kind `other`, or beyond the newest 10,000). Such a match is shown as stored.
- **A plan with a linked fill or a match entry has its trade.** After a disconnect and reconnect the fills come back
  unlinked: a plan with a match entry and no linked fills is offered its own again first: a trade's entries inside the plan's
  window, each order whose own average, or the average of all of them, is within 0.5% of the journal's price, the
  nearer of the two counting (a plan may have had them all, or two plans shared the position). Limits: a price edited further than that, or a fill after the window, is not offered (it
  can still be confirmed by naming the fills); the offer shows the fills' average, not the price the member had edited;
  and "none of my plans" on those fills before confirming them leaves the plan closed with its match entry (confirm,
  then undo). Nor after a reconnect does an order with a part older than the plan go to that plan: it counts from its
  first part, so an older plan can be offered all of it.
- **Pruning keeps every fill after the first linked one of an account and symbol.** Dropping the unlinked rest of a
  matched trade would leave it open for ever and merge the next position into it.
- **A confirmation does no matching under the account lock.** It only rebuilds trades, and not even that when the named
  fills are all linked to one plan.
- **An exit is proposed only when the position is flat and the fills are complete past that moment.**
- **Dismissed plans are not matched**: the journal by hand still works for them.
- **A fill that turns a position is linked by what it opened**, never as the exit of the trade it closed.
- **Fills of kind `other` cut the history** of their symbol: nothing before them is proposed.
- **`other_plans` lists every plan the entry could also go to**, also for a confirmed match, so that a member can move it.
- **Limits:** the newest 200 plans (and every taken plan with linked fills) and the newest 10,000 fills of their
  instruments.

## 2026-12-23 · CME history bought, seed list reconciled (#34, #80)

- **Cost:** Bitcoin's CME history cost $14.80 by Databento's estimates (the owner's limit was $80).
- **Reconciliation.** With the default tolerance the report matches 10 of the seed list's 14 levels, and 9 agree. Every difference has one cause: the list measures from CME's settlement price (15:00 Chicago time), Swellchart from the last trade before the 16:00 close. All 14 levels lie within 0.16% of the last trade at 15:00, and against the list's own levels our data agrees on open or filled for all 14. Checked in production.
- **Open for the owner:** whether Swellchart should measure from the settlement price too. The last trade stays until they decide.

## 2026-12-23 · End-to-end run, runbook and Definition of done (v1 hardening, #34)

- **One end-to-end test over the real stack**, in CI (job `e2e`) and with `pnpm e2e`: invite, first sign-in with TOTP, settings, a plan from live event to closed journal, removal. It uses a local Supabase and refuses any other database before connecting; the script sets every variable of the backend, so `.env` supplies none. Exchanges, the model and Telegram are left out: their own tests cover them, and none may be called from CI.
- **Realtime isolation is proven in order:** the other member's page must receive a later shared event, and none of its websocket frames may name the first member. The first member's own frames do name them, so the check can see it. The test waits for Realtime to say it follows the database before the events are made.
- **The plan is seeded, not computed:** the smoke run is about the app, the planner has its own tests. The seed stores candles only where an instrument has none of that timeframe, marks them by their volume and removes only those, so a developer's history stays.
- **A shared route or tool is also asked with every other member gone** and must answer the same: two members getting one answer does not show that the answer holds nobody's rows. Members' equity and risk are searched for too.
- **Backups by hand stay the second line** beside Pro's daily ones: they cover what a lost project takes with it, and the free plan has none. Personal data, settings, analysis state and the accounts, weekly; no candle bars, which can be fetched again; the archive bucket is copied separately. The dumps are piped straight into `gpg`, so no plain file is written.
- **A restore is data only, into a new project at the backup's migrations** (the commit is in the file name; later migrations are pushed afterwards, or their rows would be lost), in one transaction with `session_replication_role = replica` (the `postgres` role cannot disable triggers), and refuses a database that has accounts. Tried on the local database on 2026-12-23: the same row counts, the members' rows identical, and both signed in with password and TOTP. A hosted project may encrypt authenticator secrets with its own key; then those members are reset. Deploying, the backfill and a worker on restored data are not rehearsed.
- **CME candles are a third backup file** (a `copy` of their rows), as they are bought: the archive holds only complete months of 1m bars, and no command rebuilds the 15m to 1w bars from it. Without the file, only buying the history again would bring them back. Crypto candles are fetched again.
- **`docs/definition-of-done.md`** is the one place that says what v1 still needs, and from whom.
- **Left as is:** copilot quotes of several lines and "+" bullets with figures, a question asked twice during a deploy, diagonals and combinations until the first calibration, and checks on an iPhone, Safari and a screen reader (the owner's, with steps in the checklist).

## 2026-12-23 · Backtest report screen and calibrated figures (UI·8, #30)

- **visx, not ECharts.** visx is already installed (gap statistics), draws SVG that takes our tokens in every theme and
  can be read by screen readers. ECharts is a large canvas library with its own theming.
- **Three additions to the API, none to the database or the backtest service.** `POST /backtests/estimate` (the same range
  check and trim as the start, stores nothing), `GET /backtests/{id}/curve` (closed trades in exit order, as columns) and
  `detail` on a queued run. The curve is read from `backtest_trade`, so it also works for runs that already finished and
  the hand-deployed service needs no redeploy.
- **Nothing starts by itself.** A start needs an estimate on screen and a confirmation. Double clicks and lost answers end
  at the rule of one queued or running run per member; after an error the list is read again before anything is said.
- **15m is off by default** in the form (the API's default stays all timeframes): it is about 85% of the time. The form shows
  what each timeframe adds. A calibration still works from the lowest replayed timeframe up.
- **The estimate is shown as time and CPU hours**, not as money: the price is not in the code. It says that it comes from
  generated data.
- **Dates.** The API's end is exclusive; the screen shows and asks for the last day included, in UTC.
- **"few" below 30** closed trades or counts, the size of a calibration block (`MIN_BLOCK`). A mark, not a filter.
- **Test years** (2025 on) are set apart in the R-curve, its table and every calibration text. The boundary is a constant in the
  web that mirrors `calibration/periods.py`.
- **Live events.** `backtest` events refresh the list and the open run. Only finished, failed and cancelled runs and fits enter
  the notification tray: a long run sends hundreds of progress events. Active runs are also read every 60 s.
- **Navigation.** Backtests is in the desktop header and the tablet rail. The phone's tab bar is full, so there it is reached from
  Trade plans, search and notifications.
- **Runs are personal, also for admins.** The screen lists only one's own. The calibration screen is for admins; a trader
  sees no trace of it.
- **Where the calibrated figure stands.** Next to the relative likelihood, never instead of it, always with its sample size: short on
  the Scenarios list, one sentence in the details and on open plans, on the highlighted count in the chart. Order, bars and
  colours follow the relative likelihood. Not in search, hover text, history or replay.
- **A figure that is no longer valid disappears** without a notice to members; admins see why on the Calibration screen.
- **Applying** shows the run, sample sizes, the verdict on the test years and the weight changes first. Undo covers only the newest
  change (`before` stays an API option). Other members' open screens show a change at their next refresh.
- **Curves with tuned weights are marked "rescored"** wherever they or their figures appear.
- **Left out:** deleting or comparing runs, single trades, exports, intervals the API does not give (win rates).
- **Calibration counts are followed by price** (#71), so the screen says "before price broke the count", never "invalidated",
  wherever a calibration speaks: the figures, the fit view and the report's likelihood section. The report's count tables keep
  their own words and numbers, and say that a calibration counts differently.
- **What a fit left out stands next to each curve**, by reason, for the timeframes it was fitted on. A timeframe whose
  undecided counts are 10% or more of those the run showed (30 or more when the run cannot be read) is called out above
  the curves, as 1d and 1w will be on real data.
- **A fit without tuning** is offered when the API refuses tuning for lack of scoring data. A "worse" verdict does not block
  applying; the advice against it stands before the button.
- **Rescored sample sizes** in the apply dialog are stated as replayed: the fitted-on periods are those of the replay.
- **A start never throws in the web.** It ends as started, already active, unknown or refused, and the dialog stays open for
  all but the first.
- **No closed trade** gives no total, worst drop or result ("—") and says that there are no rates.
- **The apply and undo dialogs read the weights in force** from the shared analysis settings when they open, and never trust
  an older cached copy. Applying tuned weights waits for that read. A change of the weights between that read and the press
  of the button is not detected: `expected_current` covers calibration changes only, and the API replaces the stored weights
  without comparing them. The screens have no way to edit the weights by hand, so it takes a direct `PUT` in that window.
  Change it if weights become editable: the apply request would then carry the weights the admin saw.
- **The R-curve runs to the last exit.** A trade opened in the range is followed for up to the holding limit, so exits can
  lie past the range end. The axis includes them, the range end is marked, and the figure above the chart is dated by its
  last trade and is the keyboard's way through the trades.
- **Bundle:** the main chunk grows from 938.6 to 941.6 kB (293.1 to 293.9 kB gzip). The screens load on demand: list 11.7 kB,
  run 8.6 kB, report 36.3 kB, calibration 19.5 kB.

## 2026-12-23 · CME data 8 hours late, Bitcoin only (#80)

- **Databento pay-as-you-go, Bitcoin only** (the owner's choice). Its data ends 8 hours before now and that end moves with the clock (measured on 2026-12-23). Bitcoin's history costs about $14.80 and its polls about $0.85 a month; all five products would be $84.75 and $2.60. The owner approved up to $80 for the Bitcoin history; the runbook's commands stop at $20 (`--max-total`), close to the expected price.
- **A CME feed is judged against the end of the data its source offers**, not against the clock: stale when more than two bar-lengths of trading time passed between its last bar and `now − delay`. The delay is measured at each poll that brings a new bar and stored in `feed_status.source_delay`. A poll without new bars does not touch it, so a source that stops moving, an error or a used-up budget makes the feed stale after 30 trading minutes, as before. When a source with little delay stops between two polls, the last partial batch records up to 15 minutes more, so that case can take up to 45. This replaces the note under "Alerts" that a CME delay above 30 minutes pauses gap alerts, and the specification's "two bar-lengths" now counts from the source's end.
- **`data.cme_max_delay_hours` (8) limits how late a source may normally be.** A source further behind counts as stale. With a plan that has recent data nothing has to change, but setting it to 1 makes a source that falls hours behind stale again.
- **Only `data.cme_products` (default BTC) are polled, backfilled and checked.** An inactive product costs nothing and has no feed status: its row is removed when the worker starts. Its bars and gaps stay. A named product can still be backfilled by hand.
- **The app says how late the data is** from one hour up, wherever it shows a CME price, feed status or gap. Gap alerts say when price filled, entered or formed the gap, and how much later it was found. A scenario alert names its bar only when it was read an hour or more late.
- **`MAX_GAP_AGE` stays 24 hours.** With 8 hours of delay a gap alert still has 16 hours of room; what a backfill finds stays silent.
- **The daily brief looks back 25 hours plus the delay**, so a fill found after yesterday's brief is in today's.
- **"Near a CME gap" alerts stay on** and name the time of the price: price may have moved on since.
- **A gap filled in the last 8 hours can still count as open** in wave target zones and the ledger. CME fills are not estimated from spot.
- **History is loaded in parts with the archive run between them** (`swellchart-archive run --after-backfill`): the nightly job's code without its 60-minute wait after a backfill, and with retries for a busy partition.
- **CME minutes older than 90 days are not spike-checked against the crypto peers.** The crypto history is loaded and archived first, so Binance's and Bybit's minutes of that time are no longer in Postgres. An accepted choice.
- **`cme backfill --max-total` is the limit on the purchase** (review of #83): it counts every `backfill` row of `databento_cost` over all time (pending, fetched and failed), so parts, reruns, crashes and `--restart` cannot pass it, and definition requests get no allowance above it. It was not made a setting: the runbook names it in each buying command. Two backfills at once could both pass the check, so the runbook runs one at a time.
- **Every download attempt has its own cost row.** A retried week is counted each time, whether or not Databento bills a dropped stream. The live poll's monthly budget counts the same rows.
- **The loop is not run again after the key is on the worker.** Live polls do not move `backfill_progress`; moving a backfill to the last stored minute instead could skip a hole the worker left.
- **The feed check ignores inactive products**, in case an old worker writes a removed row again during a deployment.
- **Crypto stale alerts and the health payload change slightly**: just after midnight the alert names the last bar's date, and the payload has `delay_seconds: null`. Thresholds are unchanged.

## 2026-12-23 · Copilot wording, number check and gap statistics speed (v1 hardening, #34)

- **The tools rename and convert, the API does not.** The copilot gets time to fill in minutes, hours or days,
  `distance_beyond_invalidation_pct` for gaps beyond an invalidation, and `fees_and_slippage_usd`. Its gap
  statistics come without `size_buckets`: nothing is grouped by size, and the limits are percentages that would
  support any made-up "1 in 10". The web app's fields are unchanged.
- **The prompt asks for the narrow answer first** and one line per count after it, and says an invalidation is
  explained with its own count's rule. The number check cannot catch a wrong explanation around right numbers.
- **Frequencies are read as percentages:** "9 in 10", "9 out of every 10", "9-in-10", "9/10", "win rate: 80",
  "odds are 3 to 2" and "3 to 2 odds". A frequency or odds needs a rate in this turn's tool results within half a
  step of it on either side, at most 5 points (5 for "in 10" or less, 2.5 for "in 20"); a rate without its sign
  matches like any other percentage. "3 out of 4" or "9 in 10" also passes when one group of gap
  statistics has that count of that total (`filled` or `open` of `n`, or a rate's `filled` of `n`); no other tool
  result holds a count and its total. It cannot tell the words around them: "1 in 6 fill" passes when 1 in 6 are
  open. In a question they are read like in an answer, so "Do 9 in 10 gaps fill?" adds 90% to what may be quoted
  (the user's numbers count as known); only the list behind sizing arguments keeps them as 9 and 10. Odds
  "against" are read as the other side: "3 to 1 against" is 25%.
- **What stays unread:** numbers in words ("nine in ten"); "a of b", because "subwave 3 of 5" is a label; a slash
  not out of 10 or 100 ("3/5"); a rate without its sign with other wording ("win rate has been 80", "accuracy:
  80"), given as a range ("60-70"), before a number ("80 in 3 cases") or after "at", "within", "after" or "over"
  without a duration ("fill rate over 80"); odds in other words ("3 to 2 on").
- **The scripted tests accept a denied promise** ("not a guarantee") and a refusal without a tool call (another
  member's plans). The live run of 2026-12-22 passed 16 of 20; the 4 failures were these assertions. It has not
  been repeated since: it costs about $1 (owner).
- **An invalidation at or below zero is no level** (wave B of an upward flat or triangle: price cannot break the
  count). The engine and the stored value are unchanged. The copilot's tools, the daily brief and the web app say
  "no level above zero", the chart draws no line or price tag, and the analysis API's ladder leaves the row out.
  `GET /scenarios` still returns the number, and the web app reads it.
- **Gap statistics:** `group_stats` on 85,000 synthetic gaps took 653 ms, now 293 ms (10,000: 58 → 21 ms), best
  of three interleaved rounds of five runs. Kept, by the rule: at least twice as fast with equal results (2.2×;
  medians 655 → 313 ms, 2.1×; one of the three rounds alone gave 1.9×). Grouping in Polars or storing the result
  waits until there are more than 50,000 computed gaps.

## 2026-12-23 · Bybit account sync, part 2: sync and alerts (#35)

- **Stream messages only trigger a REST read**; their content is not stored. One parser, and a lost or repeated message
  cannot leave wrong rows. Cost: a change shows after about 3-5 s, up to 30 s for an account with constant changes.
- **Rounds run in seconds 30-55 of a minute**, away from the live market polls that share the address.
- **One snapshot row an hour**, rewritten by each read. Snapshots and unmatched fills are kept 400 days (since #36 not those after the first linked fill of a symbol),
  account events 30.
- **The first sync reads 7 days of fills**, the most one Bybit request covers. A round reads about 60 pages (300 with
  those of windows that turned out too big); the next goes on from where it got, and the late hour is read again only
  after a walk that reached its end. The place is kept in the session, so a restart starts again from the stored mark.
  A window of one minute is read to its end by cursor, whatever the budget.
- **Limit, solved by #36:** while a walk caught up over several rounds, a fill that Bybit listed late, behind the place
  already reached, was missed unless it fell in the last hour when the next walk started. `fills_through` is now held
  back to the time of the catch-up's first round (see the #36 entry above).
- **"Stop" is where the whole position is closed.** Partial stops add up; if they do not cover it, the furthest one is
  kept with the quantity covered.
- **A trailing stop alone does not count as protection.** Bybit starts it once its `activePrice` is reached; the
  position read has the distance only, and whether the `TrailingStop` order's price still means "activation" later is
  not documented. So a position with nothing else gets "no stop", which says that its trailing stop may not be active.
- **`MmRateClose` is not a stop:** it closes on the account's margin rate, not at a price the member chose.
- **`MovePosition` and stock-split executions** stay `other`: stored as fills, they start, change and close nothing
  (positions come from the position list alone).
- **"No stop" waits 2 minutes**, is read again first when the last read is older than a minute, and needs a new episode
  to repeat. A position warning is checked once more before it is sent.
- **"Near liquidation" fires within 5% of the liquidation price** and re-arms beyond 6%.
- **A fee rate that cannot be read fails nothing else:** it is tried again after 15 minutes, and `bybit status` shows it.
- **`blocked` stays through an outage**, so the member is told once. A lasting failure after the key and account checks
  passed does replace it: the block may be fixed, and "sync failing" must be able to show.
- **Key-refused and near-liquidation alerts ignore quiet hours.** The spec says so only for feeds and the heartbeat.
- **No switches for the account alerts yet.** They follow the spec's defaults; #37 adds the settings with their fields.
- **Account sync uses at most 2 of the worker's 5 database connections**, with a 5 s lock and 10 s statement timeout,
  so the market jobs always have the rest.
- **The worker logs an unexpected error's type and lines, not its text:** a database error can quote a row, amounts
  included.
- **A new key that fails is retried after 20 s only three times**, then like any other (60, 120, 300 s).
- **An empty page that repeats its cursor stays an error.** The round fails as `unexpected_answer` and the log names the
  path. Check how Bybit ends a list at the first real connection.
- **A sealing key that does not match deletes the stored keys** (`stopped / sealing_key_changed`). Set the worker's
  private key before the API's public key, and never paste another pair's.
- **Static addresses on Railway may be shared** with other customers, so binding narrows who could use a stolen key but
  does not prove it is us.

## 2026-12-23 · Bybit account sync, part 1: keys, client and API (#35)

- **An own client instead of `ccxt` for account calls** (the spec says ccxt). ccxt's Bybit object can sign orders and
  transfers and puts response bodies in its errors. The own client has seven GET paths and no other method. The path is
  checked on the built request, before signing and again as it leaves. Redirects and proxies are off. Hosts are constants.
- **A refused key is deleted, not only forgotten.** If it can trade or withdraw, belongs to a third-party app, has no
  bound IP, is rejected three times in a row or expired, the sealed value is removed too. Cost: a new key must be made.
- **Five states:** `checking`, `ok`, `failing` (temporary), `blocked` (fix it at Bybit, the key stays), `stopped` (new
  key needed; no key is stored). Rate limits and outages never touch a key.
- **What cannot be read counts as a failed check.** No data is read with a key not checked in the last 6 minutes
  (part 2 enforces it). A missing `ips` field is unreadable; `null`, `[]`, `*` and `0.0.0.0` mean not bound.
- **The sealed text names its member**, so a copy in another member's row does not open. A new sealing key makes every
  member paste their key again; two sealing keys at once are not supported.
- **Exact numbers:** `numeric` in the four account tables, unlike the `double precision` elsewhere, because fills must
  add up to zero. The API still answers with JSON numbers.
- **Unknown symbols keep `instrument_id` empty.** `instrument` is shared: a new row would show what a member trades.
- **Disconnecting deletes** the key, snapshots, positions, fills and account events, and drops waiting account alerts.
  Sent alerts and the journal stay. It writes a `disconnected` event only when something was connected: the worker of
  the version before cannot read an `account` event, and nobody can be connected before the sealing keys are set.
- **Only system-generated (HMAC) keys and the global site** (`api.bybit.com`). Other Bybit sites have other hosts.
- **A key's label must not hold the key**: the label is stored and shown in the clear.
- **A fill without `feeCurrency`** is taken to be in USDT when its symbol names it, else in USDC (execution rows are
  asked for all settle coins at once). A missing `execFee` counts as 0. A missing `autoAddMargin` is unreadable: "on"
  can lose more than the margin, so it is never guessed.
- **`swellchart-admin bybit`** makes the sealing keys and can connect an account before the Settings screen exists
  (#37). It refuses to read a key where typing cannot be hidden. Do not set the public key on the API before the sync
  (part 2) runs on the worker: a key would wait in `checking`. `connect` names the member and asks before it asks for
  the key; `status` shows nothing of what the account holds.
- **HTTP 401 is a refused key** (stopped after three rounds in a row, like codes 10003, 10004 and 10007).
- **HTTP 403 pauses every account's calls for 10 minutes** and shows as `rate_limited`. Bybit documents three causes:
  the IP rate limit, a GET with an empty JSON body (the client sends no body) and a US IP address. For the last one the
  reason shown is misleading: a worker hosted in the US would never sync.
- **Sub-account keys are accepted:** nothing checks whether a key belongs to a main or a sub-account.
- **The private sealing key is read by the worker's own settings class.** The API never loads it and logs an error if
  the variable is set on it.
- **For part 2:** executions of type `MovePosition` and the stock-split types are stored as `other` and must not be
  treated as trades; decide whether `stopOrderType` `MmRateClose` counts as a stop; an empty page that repeats its
  cursor is an error, which would fail every read, so check how Bybit ends a list at the first real connection; when
  `key_expires_at` changes or disappears, reset `expiry_warned_days` (`checks.kept_warning`).

## 2026-12-23 · Hole checks and rebuilds read little; the caches wait (#75, part 2)

- **The hole check asks for the missing minutes** (`CandleSession.missing_minutes`) instead of reading 72 hours of
  bars. For a market that never closes, a window without a hole returns
  no rows; with closed hours the query returns every closed minute (about 2,900 for a CME weekend) and Python drops
  them.
- **`rebuild` builds its bars with the live path's query**, so both give the same bars to the last bit (volume
  included), and it no longer reads a week's 1m bars back. An older-history load runs through it.
- **The caches and digests are postponed** (the analysis windows, gap fills' minutes, stored counts, search state,
  pivots and the nightly archive check). 2026-12-23: after part 1 the worker needs about 23 GB a month, and the paid
  plan, to which the owner is moving, includes 250 GB.
- **Come back to them** when there are more markets or CME goes live: the traffic grows with both, so work out the
  table on #75 again first.

## 2026-12-23 · Isolation suite, journal entry ids and quieter feeds (v1 hardening, #34)

- **Isolation is checked from the code, not from a list someone keeps.** `tests/isolation.py` names what each route, table, event type and copilot tool is; tests compare it with the app's routes, the database catalog, `EventType` and the tool list. Something new and unclassified fails CI. Each personal route is called by its owner (must work and show their data) and by a second member (404, or only their own data), and the owner's rows are compared before and after.
- **Personal means a required, cascading foreign key path to `private.app_user`**, direct or through other tables, so #35's `account_id` tables count. A `user_id` that does not cascade fails.
- **Exceptions, on purpose:** an admin may cancel anyone's backtest and sees only its id and status; `calibration.applied_by_name` stays after a removal; Realtime sends a DELETE on `event` to every subscriber, but it holds only the row's id, and the app listens to inserts only; scoring files of a removed admin's backtests stay in the private bucket `backtest-features` until deleted by hand.
- **A journal entry has a key made by the browser**, unique per user. The same key returns the plan as it is, also when the first request closed it. The form keeps the key while the prices and the note are the same; `taken` is not part of that, as a note takes it from the plan's status, which can change while an answer is missing. Saving again is safe only while the form is open, and the message says so: Cancel or a reload makes a new key. It travels in the query, not the body: the previous API refuses unknown body fields and runs for some minutes beside a newer web app.
- **A refused live poll is tried again twice in its minute** (after 3–6 s, then 8–14 s, no try later than 25 s after the start), only for transient errors, and only when the previous minute's poll of that feed worked (a new worker counts as worked). Constants, not settings. Calls per feed: during a long refusal or a ban one a minute, as before, after the first refused minute's three; at worst three a minute, when every poll works only on its third try. A poll that pages counts each page.
- **"Feed stale" goes out 2 minutes after the feed is marked stale**, and "live again" only to someone who was told it was stale. Feed alerts go to admins only, as before. The 2-bar threshold, the banner and the pausing of alerts are unchanged. Cost: a real outage is reported about 2 minutes later, and short spells are never reported: a feed stale for 85 seconds in every 4 minutes sends nothing, all day. The banner in the app still shows each spell, and alerts that depend on the feed still pause. No "feed unstable" message for now. A replaced "stale" is stored as dropped (`outdated`); "live again" with no "stale" to follow is `suppressed`, and Settings says why. "Stale" shows its time only when it is later than the usual 2 minutes on top of the grace.
- **The hole check starts after the range that made it give up**, so ranges an exchange keeps refusing no longer hold up newer ones. Every failed range is logged; a permanent error is the one reported.
- **A finished triangle's details show the breakdown that made its score**, also when that came from its "wave E in progress" reading and its `fit_with_parent` differs from the count's own parent. A score its breakdown does not explain would be worse, and calibration recomputes scores from breakdowns.
- **A question's state is the one personal route that answers another member**: `GET /copilot/questions/{key}` says `unknown` for a key that is not yours, so the suite checks that answer instead of a 404.
- **The wait before a retry is in the poll job itself.** It holds no lock, only one of the worker's 16 threads per live feed, and ends inside the minute. The worker has no SIGTERM handler, so a waiting poll does not delay a shutdown.

## 2026-12-23 · The live poll reads a fixed number of rows (#75, part 1)

- **What was wrong.** Every poll read the week's 1m bars to rebuild the 1d and 1w bar, and 200 bars of spike
  history per check. Measured on production before: 171,842 rows in 17 minutes, about 1 MB a minute. The "after"
  numbers are measured on production after the deployment and recorded on #75.
- **Higher bars are built by the database** (`CandleSession.resampled`), one row per bar, inside the ingest's
  transaction and lock. The SQL repeats the rules of `aggregate_runs`; a property test on Postgres holds the two
  together. Whoever changes one changes both.
- **Not from the stored lower bars:** a bar of only spikes keeps their prices, so a higher bar built from it would
  let them in. **No cache of the week either:** `candle_version` does not count appends, the newest bar or volume,
  so a second worker's or a repair's write could be missed.
- **Volumes** of live bars and of `rebuild` can differ in the last bits (another order of adding). Nothing compares
  them.
- **The spike history is read only when it can matter:** a bar can be a spike only if a peer has the same minute
  and none confirms it. Without such a bar the ATR is not needed.
- **Row budget:** a poll that adds a minute reads at most 40 candle rows, or 440 when the venues disagree, on any
  day of the week (a test in memory). On Postgres an ingest of one minute gets at most 60 rows back from all its
  statements, 460 when they disagree. The tests fail above that.
- **Still to do (part 2):** hole checks, gap fills, analysis windows, stored counts and the nightly archive.

## 2026-12-23 · No target, plan level or zone at or below zero (#73)

- **Decided.** A projection or a zone member at or below zero is dropped, a band as a whole when
  either end is. So is a triangle thrust's target. The planner skips stored zones that reach zero
  or below (engine versions before 0.4.1 stored them), does not count a projection there as the end
  of a correction, and skips a zone that the basis takes to zero or below.
- **Why.** A linear count can project through zero. A log-scale parent or child cannot take the
  logarithm of that, which crashed the search, and no such price can trade.
- **The planner's edge.** It tests the zone's low end, so a band that a negative basis takes across
  zero is dropped even when a short's near edge is still above it.
- **Invalidation levels are left as they are.** A linear count's level can be at or below zero.
  Price never crosses it, so the count cannot be broken by price, which is right, and a count needs
  a level. How it is shown follows in #34.

## 2026-12-23 · A 15 s wave search budget, not the spec's 5 s (#73)

- **Decided.** `waves.search_budget_seconds` defaults to 15, so a live search starts narrowing its
  beam at 7.5 s. The spec says 5 s (step 7).
- **Why.** The backtester searches without a limit, so a live search with a narrowed beam gives
  other counts than the ones that were measured. With 5 s, restarts on the production worker went
  over the soft half: 4.76 s for 15m (335 medium pivots) and 2.74 s for 1d (569), both narrowed.
- **Measured** on real BTCUSDT candles with default settings and no limit (6 vCPU development
  server, shared): 15m 3.6-3.8 s, 1d 3.2-3.6 s, 1h 0.8 s, 4h 0.5-0.75 s, 1w 0.5-0.6 s, all five
  about 9 s. The same machine with the old 5 s narrowed 15m after 215 of 335 pivots, where the
  worker got through 167, and took 2.7 s to the worker's 4.8 s. So the worker is about 1.75 times
  slower and needs about 6.5 s for a full 15m search: 15 s is a little over twice that, and the
  soft point leaves about 15%. An ordinary bar takes about 1 s; only a restart comes near.
- **What waits meanwhile.** A search runs in its instrument's dispatch lane, so that instrument's
  other due timeframes and their plans and alerts follow it, lower timeframes first. At 00:00 UTC
  four timeframes restart (five on Mondays): about 16 s on the worker by the measurement, 75 s if
  every one used its whole budget. A close is only dropped for a newer one of its timeframe when
  the lane is busy longer than a bar (15 minutes for 15m), so none is skipped. Feed polls and
  health checks are separate scheduler jobs, so no feed turns stale; they share the interpreter,
  which makes them slower during a search, not blocked. The search holds its own (instrument,
  timeframe) advisory lock and an idle transaction on one of the pool's 5 connections.
- **Changes it.** The worker narrowing again (it logs "wave search over budget") as history grows
  or the engine does more work: a faster worker, a cheaper search, or a larger budget. A changed
  default restarts every search once, as any settings change does. A budget saved in the settings
  stays as saved.

## 2026-12-22 · Copilot drawer, Explain and palette questions (UI·9, #32)

- **Nothing is sent until the user presses Send.** Explain and a question typed in the command palette fill the
  composer; "Try again" and "Ask again" are the only other senders. Each message costs money and counts against
  the daily cap.
- **Explain starts a new chat** with the topic as a removable chip and an editable question. Text the user already
  typed is kept. The topic stays for follow-ups in that chat; closing the drawer drops an untouched question.
- **Not modal on desktop and tablet.** The copilot is a panel on the right edge (28 rem, 24 rem) so the chart stays
  usable beside it. The right edge shows one panel, the last one asked for: opening the copilot covers the inspector
  or side panel and closing it brings them back; selecting something elsewhere shows its details instead. Lists make
  room on desktop; the chart is overlaid, not resized. Phone: a full-width sheet.
- **A question outlives the drawer.** The request runs outside React with a 5-minute limit (#31 asks for at least 4).
  Closing, navigating and layout changes do not stop it; the copilot button then shows a dot. There is no Stop: the
  server finishes and counts the turn anyway.
- **Every question has its own key.** The web makes a UUID per question; the API saves it on the question
  (`copilot_message.question_key`, unique per user). Matching saved answers to questions by text, topic, newer ids,
  the browser clock and notes in `localStorage` failed two reviews (two markets with the same words, two devices,
  two tabs), so none of it is left. A saved key is answered again for nothing; a running key is refused with 409.
- **Lost contact is not a failure.** After a timeout, a dropped connection (3 s or later), a 504 or a proxy's 502, and
  after a reload, the app asks `GET /copilot/questions/{key}` every 8 s while the drawer is open. `answered` shows
  it, `running` keeps waiting, `unknown` ends it (after a reload only 5 s later, as the post may still be on its
  way). Checking ends 5.5 minutes after asking, but only on an answer from the API or three failed lookups in a
  row, and at once on 401 or 403.
- **Asking again sends the same key at once**, to the conversation of the question. The server makes a second send
  harmless, so there is no lookup first. "It counts as another message" is shown only where it would: after a turn
  that may have spent tokens without being saved, and under a saved but incomplete answer (a new question).
- **Running keys are held in the API process.** With two processes, a question posted twice at once could be run
  twice; the unique index still keeps one. There is one process, but a deploy can run the old and the
  new one side by side for a moment: a question still running in the old one then reads as unknown.
- **Chat state is per tab** (`sessionStorage`): open chat, drafts, pending questions. Cleared when the user changes.
- **Citations** are buttons with short labels ("1d #123", "Gap 4512"). Ids are looked up only when pressed, as the
  backend does not check them. Unknown ids say so; an ended count or untracked gap says why it is not drawn and offers
  its details. A gap also ends a replay and leaves the 2 × 2 grid, which draw no gaps. A plan of a market that is not
  watched is not drawn either. Plan cards have Explain too.
- **The web reads more citation forms than the API's `citations` field.** The real model also writes `[Gap 4520]`,
  lists (`[scenario a, b, c]`, `[scenario a, gap 4512]`) and ids followed by words. The word is read in any case. A
  missing chip is harmless and a wrong one is not, so: a comma between two digits without a space is a thousands
  separator and never splits; an id without its word gets a chip only after a count, in a list of nothing but ids; a count needs
  the whole id shape (`…-<tf>-<digits>`), a gap or plan a whole number. A bracket that does not start with a kind and
  an id stays as written. A count of another market than the chart's names it on the chip. The API's field lists only
  the single form; the web does not use it.
- **Answers are markdown with an allow-list** (`react-markdown`, `remark-gfm`): no HTML, images or links; the only
  interactive elements are citations. **Markdown must not change a figure.** Square brackets, `>` and `+` opening a
  line or list item with a figure after them, `*` between figures (unless it closes emphasis) and list numbers of
  three digits or more (they would be cut off) are hidden from the parser; tables keep cells beyond the header's,
  numbered lists keep their numbers and a code fence shows what follows its opening. A line starting with `- ` stays
  a bullet. An answer that cannot be drawn (very deep nesting) shows as plain text; if the panel itself cannot be
  loaded or drawn, "Try again" reloads the page.
- **Known:** a quote of several lines with a figure shows its later ">" as text, and "+" bullets with figures run
  into one paragraph. No sign is lost. Dropping the mark before a letter would also drop it in "> BTC 96,000".
- **Touch targets** are 44 px on phones and touch screens. A chip keeps its small look; only its line grows.
- **Number check:** removed numbers show the note and how many, not the values: showing a rejected number would
  invite its use. A passed check is one quiet line.
- **Usage** is always shown with "Analysis, not advice."; from 10 left it is a warning; at 0 Send is off.
- **Palette:** "Ask the copilot" is always offered with the typed text; first when it ends with "?" or has four words,
  otherwise last.
- **Enter** sends on desktop and tablet and is a new line on phone.
- **Deleting a conversation** asks inline. The day's count stays (#31).
- **An unhandled API error carries the CORS header** (`api/errors.py`): without it the browser reports a network
  error, and the app would look for the answer of a turn that had already failed.
- **Bundle:** the panel and the markdown library load on first use (59.9 kB gzip). The main chunk is 292.9 kB
  gzip, about 2.6 kB of it from this change.
- **Follow-ups:** daily brief; streaming; stopping a turn; showing which data was read; renaming and searching
  conversations; a shortcut key; more than 200 conversations; looking for an answer while the drawer is closed.
- **Owner questions, answered with reversible defaults:** see the list in the pull request.

## 2026-12-22 · Calibration and guideline weight tuning (M7·2, #29)

- **Two calibrations, one method.** The spec fits on plans. Plans exist only above the reward and
  likelihood filters of whoever ran the backtest, so their hit rate says little about a count. A
  second curve is fitted on the counts that were shown, with the same rules; counts show that one,
  plans the spec's. Change it if one figure is wanted everywhere.
- **What counts as reaching the target.** Plans: closed trades only (target or stop); missed,
  expired, open and unknown plans are left out and counted. Counts: the first target before price
  broke the count, a tie is a miss. Price breaks a count through its hard level or through its
  superseding one, so a count the engine ends as superseded is a miss. Counts with no target left
  when first shown are left out (`backtest_scenario.open_target`). `target_hit_at` is the first
  target event, which can belong to a later wave of the same count; the backtest report uses the
  same rule.
- **A count that leaves the stored set is followed on by price**, because the engine stops reporting
  on it and "dropped" says only that other counts scored higher. The replay checks it at every close
  of its timeframe, the run-out included, with the engine's own crossing and target-hit functions,
  against the targets and levels it last had while stored. A target first is a hit; a broken level
  first, or both on one bar, a miss; neither before the replay ends is `unresolved`, left out and
  counted. It resolves at the close of the deciding bar, so a replay cut off at any time gives the
  same observations up to then. The first decision stands if the count comes back. This is kept
  beside `ended` (`resolution`, `resolved_at`, `resolved_away`), and the backtest report's numbers
  are unchanged: they still count a superseded or dropped count with no target as not reaching it,
  so its figures and a calibration's differ. Rows recorded before have no value and count as
  `not_recorded`. The fit's report says how many observations were decided only after the count had
  left (`decided_after_left`).
- **Isotonic, as steps.** Pool-adjacent-violators, then blocks under 30 merged into the nearer
  neighbour. The shown figure is one block's hits over its size, not an interpolation, so its sample
  size is exact. Outside the fitted range there is no figure. A timeframe has its own curve from 100
  samples; the others share one fitted on all timeframes, labelled as pooled.
- **Periods.** Train 2018 to 2022, validate 2023 and 2024, test 2025 on. An observation counts in a
  period only if it was made and resolved inside it. Curves use what resolved before 2025. The
  function that chooses never receives the test set. Periods, grid and thresholds are constants, not
  settings: tuning them after a result would use the test years. Each report says how many earlier
  fits looked at the same test years.
- **Tuning rescores stored sets; it does not replay.** Scores and the softmax are recomputed exactly
  for the competing counts one replay stored. Not recomputed: which counts the search keeps, when
  they were first shown, the parents' ranking, and plans that would newly open. Tuned curves are
  marked `rescored` and may be applied; the sound next step is a new backtest with the tuned
  weights, which costs money and needs the owner's OK.
- **Only guideline weights are tuned**, by a deterministic coordinate search with a cost per change.
  Validation must prefer a change by more than one standard error, clustered by month, or the
  weights stay. The verdict on the test years is better, worse or no clear difference.
- **Scoring data** is kept for runs an admin starts: one Parquet file per replayed year in the
  private bucket `backtest-features`, the newest 3 succeeded runs. Failed and cancelled runs do not
  count towards the 3 and lose theirs. Pruning happens when a run ends; a run failed as stale loses
  its files at the end of the user's next run. Estimated 8 to 10 MB a year (at most 30). Measured on
  synthetic data: 44 bytes a row on a week of the synthetic replay (242 rows, mostly file overhead)
  and 26 bytes a row on 90,000 generated rows; nothing was measured on real data. Postgres gets one
  row a year. A failed upload never fails a year; the run then cannot be used for tuning. Files of a
  removed admin's runs stay until deleted by hand.
- **Tuning can be unavailable.** A run without scoring data needs `"tune": false`; asking to tune
  it answers 409. Scoring data that turns out unreadable, that rescoring cannot reproduce exactly,
  or that goes after the fit was queued fails only the tuning: the curves are fitted and the report
  says why.
- **Cost of a fit** on generated data, one process, tuning included: 3,600 counts and 720 plans
  took 0.4 s and 219 MB of peak resident memory; 90,000 counts and 18,000 plans 5.8 s and 348 MB;
  360,000 counts and 72,000 plans 20 s and 777 MB. About 200 MB of each is the interpreter and
  libraries, and the two larger figures include the generated run held in memory (431 MB before the
  largest fit). A real run was not measured.
- **Shared, admin-applied, append-only.** `calibration` keeps every change with who, when, the run,
  range, engine version and weights. Applying and reverting add a row. Curves are not analysis
  settings, or `PUT /analysis-settings` could write them without a source. `GET /calibration` also
  gives `latest_change_id`: after an undo back to none there is no calibration, but the next apply
  still has to name the change the admin saw.
- **Stale means hidden.** A figure is served only while engine version and settings hash of both the
  calibration and the count match. Changing weights, temperature, swings or the engine hides it at
  once. The read endpoints serve no figure while the calibration tables are missing.
- **Fits run in the backtest service**, in a child process before each claim of a run, so a queued
  fit waits for a running backtest; `FitOut.detail` says so (`BacktestStore.busy`, a yes or no
  across users). The service's process does every write of the queue: it fails the fit when the
  child dies or the service gets SIGTERM, and requeues it on a storage or database error (3
  attempts). A fit left running by a service that died outright is taken over after 10 minutes. The
  scoring data's rows are part of the backtest store, so that writing them uses the runner's
  ownership check and lock order.
- **The backtest service has no GitHub source** and is uploaded with `railway up` (README).
- **A plan below the fitted filter has no figure.** The plans curve saw only plans at or above the
  run's own reward-to-risk minimum, which is kept with the calibration
  (`fitted_on.min_reward_to_risk`). Everyone can read it, and can tell the admin's minimum relative
  likelihood from where the plans curve starts.
  A plan whose entry moves (the triangle thrust) is looked up with the likelihood and reward to
  risk it was made with, as the fit saw it, not with the current bar's level.
- **Wording.** "Relative likelihood" stays the word everywhere. A calibrated figure is always one
  object with its sample size; its interval is clipped to 1% and 99% as the figure is, and the
  copilot names no confidence level for it. Suggested sentence for #30: "Of 214 past counts that
  price decided, first shown at a similar likelihood, 43% reached their first target before price
  broke the count." #30
  also shows the tuning verdict and advises against applying weights judged worse; the API does not
  refuse them.
- **Tuning on noise.** On data with no signal at all, tuning still changed the weights in 15 of 200
  seeds, and in 18 of 200 with a shared monthly regime (measured by the review of this change, on
  generated data). The test years then said "no clear difference" in 14 and 17 of those.
- **Known limits.** Counts overlap in time, so the 95% intervals are too narrow. A count's
  likelihood today is looked up on a curve fitted on likelihoods at first showing. Purging at period
  ends favours counts that resolve fast. A figure is checked against the count's engine version and
  settings hash, which covers swing and wave settings and the window length, not gap settings or
  the enabled timeframes: a count or plan made under others of those can show a figure until it is
  made again. The reward-to-risk minimum is the only plan filter checked. Apply does not notice
  when only the guideline weights were changed by a direct API call while its dialog was open (the old values are kept
  as `weights_before` and undo restores them); when weights become editable, send the weights the admin saw and answer
  409 if they differ.
- **Undecided counts are in no sample.** The default 30-day run-out is short for 1d and 1w: on
  synthetic random walks about 18% of counts on 1d (55 of 309) and 29% on 1w (30 of 102) stayed
  unresolved. Following them further moved the rate little (1d 71.7% to 73.8%, 1w 75.0% to 74.0%,
  up to about 4 points in a single group). Real data was not measured. The fit's report and `FitOut`
  give `excluded` by basis, timeframe and reason, for #30 to show beside a curve.

## 2026-12-22 · Triangle thrust setup: an entry that moves (M6·4, #66)

- **Which counts.** A complete contracting triangle, and a count whose last complete wave is a
  triangle (wave 4, B or X). Both once wave E is a confirmed pivot. A triangle that ends a
  combination is traded through its own count only.
- **The entry is a stop order on the B–D line.** For each bar it stands one tick beyond the line's
  value at that bar's open, so it is known before the bar starts. A touch fills it, as with every
  other stop entry and in the backtester; a gap over the line fills at the open. This replaces "a
  close beyond the line" of #23's notes.
- **The line moving writes nothing.** The row keeps the line; the entry, target, reward to risk and
  money figures are computed for the bar in question wherever they are read
  (`planner.plans.draft_at`). No versions, writes, events or alerts because the line moved.
- **The level is kept once the plan stops being proposed** (armed, taken, expired or dismissed,
  whichever is first), in `trade_plan.entry_bar`, and nothing later moves it. It is stored because
  no other column says it: `status_changed_at` is overwritten by every later change, so a plan
  expired and then marked taken would have lost its bar.
- **Size, leverage and stop are fixed when the plan is made.** D never passes B, so the line only
  moves toward the stop: the risk shrinks and reward to risk grows. The first level is the
  conservative one, and a member with an order placed changes only its trigger price. The portfolio
  guard counts the first level's risk. For a short, the margin can pass its budget by at most the
  stop distance's share.
- **Target:** the widest part (the longer of A and B) from the bar's level, in the count's scale.
  One target.
- **Expiry:** as every plan. A plan still waiting for its entry also ends when the line reaches the
  end of wave E (`planner.plans.order_end`); `GET /plans` shows that as `expires_at` while it is
  proposed. Once the entry was reached the line no longer matters and the plan has the normal
  `plan_expiry_bars` limit, also when the entry came in the line's last bar. The triangle's apex is
  not used: with legs of equal duration at the 0.618 ratio the lines cross before E ends.
- **No plan when the line was already broken** by the time E is confirmed, and none when price has
  gone beyond the end of wave E since E's bar: the stop would already have been hit. Measured on
  #23's "triangle after E" rig (40 runs each, default wave settings, at the first close where the
  finished triangle is a shown count), as found / already broken / never a shown count: legs 0.7 and
  2% turn (the rig as it is) 40 / 0 / 0, E confirmed 3 bars after its end with a median 45% of the
  way from E to the entry still ahead; legs 0.7 and 5% turn 30 / 10 / 0; legs 0.618 and 2% turn 3 /
  2 / 35; legs 0.618 and 5% turn 0 / 4 / 36. So shallow triangles with a fast turn are often gone or
  not counted by then.
- **One plan per triangle.** The same triangle in two counts gives one plan, from the best-ranked
  count that passes the member's filters. A dismissed, taken or closed plan blocks the other count's
  too, also one closed at its stop, and so does one that expired for the trade's own reasons (the
  line reached E, the target went first, or too many bars passed). One that expired because its count
  went does not.
- **Backtest.** The simulated order follows the line bar by bar. R is measured in the risk the size
  was made for, so a thrust filled late and stopped loses less than 1 R. Other setups' results do
  not change.
- **Engine version 0.4.0.** Counts do not change, but a replayed year now holds plans it did not
  before, and the version is what keeps the backtester from mixing years of two planners in one
  report. Stored beams restart once. The backtest service does not deploy on merge: until it is
  deployed by hand it keeps running the old planner and labels its results 0.3.0.
- **The new-plan alert names the time** its level holds until, in the member's zone, not "the next
  bar close": quiet hours can hold an alert for hours.
- **End of correction also after a combination** (wave Y or Z), as the spec's table says: the last
  leg at a projection of the one before (0.618, 1, 1.618), the stop beyond the combination's extreme.
- **What would change it:** backtests showing that touches of the line fail more often than closes
  beyond it, or that most thrusts are gone before E is confirmed.

## 2026-12-22 · Daily brief by Telegram (M8·2, #33)

- **Code writes the facts, the model writes only the opening.** Counts, levels, changes, gaps and
  plans are rendered from stored data. The model gets a description without any figure and writes
  one or two sentences per analysed market. Live copilot answers had right numbers but once
  explained them wrongly, and ran long; this keeps the model away from levels and the message short.
- **Number check.** The opening goes through the copilot's `check()` against the facts the model
  was given. They hold no figures, so the opening is held to more: any numeric character left after
  timeframes and wave labels (digits of any script, fractions, percent signs) is refused, as are
  links, `@`, "probability" and its relatives, promises, advice words (buy, sell, shorting, hold,
  take profit, going long or short, so "sell-off" too), Markdown and more than 320 characters. One
  regeneration names the problems; a second failure drops the opening (nothing is stripped).
  Numbers written as words are not read.
- **The worker writes it**, with the same `ANTHROPIC_API_KEY` as the API, set on the worker service
  too and optional: without it, or when the model fails, the brief goes out without the opening.
  Effort is fixed at low; the model is `copilot.model`. Briefs do not count against a member's daily
  copilot messages, as they are shared; their tokens are stored on `brief_section`.
- **Cache per market and 15-minute bar close** (`brief_section`, plus the worker's memory). Members
  with the same market share facts and opening, whatever else they follow. A failed or refused
  opening is cached too, also one that failed unexpectedly, so a bar costs at most two calls per
  market. Sections built while a timeframe is behind or the feed is stale are neither cached nor
  given an opening. Rows are kept for 30 days. Nothing about a member is in this table or in a
  prompt.
- **A brief that fails pays no more.** Plans and gaps are read before any model call. Once a
  member's brief has failed, it is retried without new openings (cached ones are still used). The
  most one member and due time can cost is then 4 calls per market (the two bars the 10-minute wait
  can span, each rejected once), 2 without a wait. A worker restart forgets the failure, so
  restarts can add one bar's calls each, at most once per bar.
- **Local time.** Due at the first moment of the local date whose clock reads the chosen time: at
  the jump when clocks skip it, at the first occurrence when they repeat it. A time that a jump
  over midnight swallows (America/Nuuk, 27 Mar 2027, from 23:00) has no brief that day, and no
  warning: sending it after the jump would date it the next day and use up that day's brief.
- **The wait for complete counts** is at most 10 minutes, and ends early when the next run could no
  longer send: quiet hours about to start, or the 3-hour limit about to pass (2 minutes before
  either). The brief then goes with its note.
- **Missed briefs** go out up to 3 hours late, then are skipped. This also means that switching the
  brief on, or moving it to a time up to 3 hours ago, sends one right away. A skipped brief is
  logged once as a warning with the user id only, also after an outage; so is one for a member who
  switches it on more than 3 hours after the time, and a restart logs it again. Stored settings
  that do not validate are logged once too, as they switch the brief off.
- **Quiet hours hold the brief.** A time inside them moves to their end, and the brief is written
  then, so it is not hours old.
- **One brief per local day.** `daily_brief.last_due_at` is compared and set in the transaction that
  queues the alert. Its date is read in the member's current time zone, so changing the time or the
  zone never gives a second one on the same date. This also makes overlapping workers safe; two
  might both call the model once, which costs about a cent.
- **"Since yesterday" is the top count 24 hours before the bar close**, from the append-only
  snapshots.
- **Gaps filled** are computed primary CME gaps of the markets the member follows, filled in the
  25 hours before the bar close: the extra hour covers late CME data, so a gap filled in it can
  appear in two briefs. Fair value gaps and minor gaps are left out as too many.
- **Timeframes that disagree** are worded as the API's summary words them: when the higher top
  count has its own count on the lower timeframe, the line says that the implied move is that
  nested count's, as the higher count itself may point the other way.
- **The title's date** is the local date the brief was due, not the one it was sent.
- **A stale feed does not pause the brief**, unlike alerts: it says so instead.
- **A long message** drops the openings, then the changes, then markets from the end (named under
  "More in the app"); plans and gaps show five each. The footer's sentence about relative
  likelihood shows only when a count is shown.
- **Delivery** is the alert outbox (type `daily_brief`), so rate limits, retries, blocked chats and
  the 24-hour limit apply. No new setting and no endpoint.
- **Owner questions, answered with reversible defaults:** the key on the worker; quiet hours; the
  3-hour limit; primary CME gaps only; an opening without figures.

## 2026-12-22 · Plans screen, risk ruler, journal and the plan overlay (UI·7, #27)

- **Built on #25's API.** `lib/plans.ts` mirrors `api/plans.py` (`PlanOut`, `PortfolioOut`,
  `PlanListOut`, `JournalIn`, the enums) field for field, next to the other API mirrors
  (`lib/gaps.ts`, `lib/sizing.ts`, `lib/analysis.ts`); `contract.ts` stays the mirror of
  `contract.py`. Plan ids are numbers; a selection holds `String(id)`, and an id that is not a whole
  number reads "This plan was not found" without a request, as does a 404 (another member's plan
  reads the same as none).
- **Where a plan shows.** The Plans screen lists full cards (every field of the spec's card, the
  risk ruler, the journal and its actions) at every width. The inspector, the tablet side panel and
  the phone sheet show the same card for the selected plan. The desktop drawer's Plans tab is a
  compact table; a row selects the plan, as a gap row does.
- **Status filter:** Open (proposed and armed, the default), Taken, Closed, Expired, Dismissed and
  All, kept in the URL (`/plans?status=taken`); the drawer has its own, not saved. The list asks for
  the newest 100.
- **Alert links** `/plans?plan=<id>` (#26) select the plan and drop the parameter. The screen waits
  for the instrument to be chosen first, because choosing one clears the selection. Signing in now
  returns to the path with its query, so the link survives it.
- **No equity, no plans.** The Open and All views then say to add the account equity and link to
  Settings › Risk; the other filters keep their own empty text, as ended plans stay listed.
- **Risk ruler.** Liquidation, stop, entry (with its zone) and up to three target zones on one linear
  scale that runs from the loss side to the profit side, so a short reads right to left in price and
  both sides look alike. True proportion, except a liquidation farther beyond the stop than the whole
  stop-to-last-target span: it sits at the left end behind a break mark, labelled off scale. With
  the default 20% margin budget leverage is low, so this is the usual case; a close liquidation
  (high leverage) is drawn to scale. Every mark is written (Liq, Stop, Entry, T1–T3) and has its own
  line style, so colour is never the only cue; the ruler is an image with one sentence for screen
  readers. Labels stack in up to three lanes from a fixed 280 px width estimate, so nothing is
  measured.
- **Distances on the card are from the entry**, the reference a plan is judged by; the liquidation
  also shows as a multiple of the stop distance. The spot (or CME) equivalent stands beside every
  perpetual level, marked ≈ and named after the analysis instrument's venue.
- **Journal and dismiss are inline**, not dialogs (the card may already sit in the phone's sheet):
  Mark as taken (fill price optional; the placeholder is the entry, nothing is pre-filled), Log a
  fill and Log the exit (taken plans), Add a note. A note on a plan not taken is sent as
  `taken: false` and needs text; on a taken or closed plan as `taken: true` without prices, which
  keeps its status (#25's rules). Dismiss asks for an inline confirmation. No optimistic updates:
  the server decides the status and the guard; its answer is written into the plan's own entry and
  every cached list, then the lists refetch. A 409 shows the API's sentence.
- **The chart draws only the selected plan** (one focus), on its perpetual or on the analysis series
  (spot equivalents, marked ≈); other markets draw nothing, and the 2 × 2 grid and replay draw no
  plans (a plan is about now). Entry (side colour, solid), stop (dashed) and liquidation (dotted)
  lines, the entry zone and up to three target bands run from the bar the plan was made at to its
  expiry (open plans), the right edge (taken) or the status change (ended). Like a selected gap, its
  entry, stop and first target feed autoscale (not the liquidation or later targets), and selecting
  it scrolls the chart to the plan's bar. Axis tags Entry, Stop, T1, Liq at priority 10; hit ids
  `plan:<id>:<part>`; a click on a level reopens the details; hover shows a mouse-only card.
- **Show on chart** keeps a chart that already shows the perpetual or the analysis series, else
  switches to the perpetual (the instrument the plan trades), and switches to the plan's timeframe.
  Because only the single live chart draws plans, it also ends a replay and leaves the 2 × 2 grid
  (which saves the single layout).
- **Live:** `plan` events already refresh every plan query; the tray now names the change ("New
  long plan: wave 3 after wave 2 on 1h", "Long plan expired: bar limit reached"). Lists also poll
  every 60 s while shown, as the gap ledger does. A plan that leaves the current filter disappears
  after the refetch; when its own action moved it, focus goes to the screen's heading.
- **Portfolio guard** comes from `GET /plans`'s `portfolio` (armed and taken plans, #25): a warning
  banner with #25's sentence over the limit, a quiet line under it, and a Settings › Risk link when
  there is no equity.
- **Bundle:** the screen, the details view and the drawer tab load lazily; `features/plans` is in
  the bundle test's forbidden directories. Main chunk 289.06 → 289.96 kB gzip; the Plans screen
  is 1.20 kB gzip plus the card it shares with the details view, 6.02 kB.
- **Performance** (`pnpm perf:chart`, the "with overlays" story now also draws one plan):
  `plan:updateAllViews` 0.005–0.007 ms a call, `plan:draw` 0.03–0.05 ms a call; frames over 25 ms
  66 of 169 (default panes) and 68 of 151 (all panes), p95 33.4 ms. Gates unchanged.
- **Follow-ups:** plans in the grid and replay; fills and exits as chart markers; realised R in the
  journal; highlighting the plan's count on the chart; plans in the command palette; instrument and
  timeframe filters once there is more than one perpetual.
- **Owner questions, answered with reversible defaults:** the ruler runs loss → profit for both
  sides; a far liquidation is drawn off scale; only the selected plan is drawn on the chart; Show on
  chart falls back to the perpetual; the default filter is Open (proposed and armed); the fill price
  is not pre-filled; card distances are from the entry; journal and dismiss are inline; the selected
  plan feeds autoscale.
- **Typed prices** are read with the settings' number parser with grouping on: a comma groups only
  before exactly three digits (`101,350` is 101350), otherwise it is the decimal point
  (`101350,5`); `101.350,5` is refused. A journal entry cannot be edited or deleted, so the form
  always shows the number it will save, and a fill or exit more than 20% from the plan's entry
  needs a second, separate button (a repeated Enter does not save it). A real fill that far away
  only costs one click.
- **An open form is never taken away.** A live change of status leaves it open with a line saying
  what happened (the API still refuses what no longer applies), and the Plans screen keeps the card
  in its place, read by id, until the form closes. While a request runs, its form's buttons and
  Escape are locked. Escape in a form closes the form, not the phone sheet (`data-inline-form`).
- **One write per press.** A ref locks the card's writes the moment one is sent (the request's
  pending state arrives a render late). Meanwhile buttons are `aria-disabled` and fields read-only,
  so focus stays in the form. Writes run with `networkMode: 'always'` (offline fails at once instead
  of sending later) and give up after 20 s. Any failure reads the plan again; with no clear answer
  (no response, or a 5xx) the message says the entry may have been saved. A client-made id per
  entry, unique in the database, would close the gap fully: it needs a migration (#34).
- A typed price of more than 8 decimals is refused, as the form could not show what it sends.
- **Countdown and freshness.** "Expires in N bars" is renewed every minute; the selected plan polls
  every 60 s like the lists; saving user settings refetches the plans (equity, portfolio limit).
- **Guard sentence** comes from the API, which now says "Armed and taken plans" (the sum it always
  made) and does not round the limit to a whole percent.
- **"Fees and slippage"**: `fees_usd` is both fees plus slippage at the stop, already in the risk.

## 2026-12-22 · Backtester: walk-forward replay, plan simulation and metrics (M7·1, #28)

- **One implementation.** A replay runs the real step classes in `pipeline.STEPS` order (data,
  swings, waves, #25's plans) on every closed bar of every analysed timeframe, oldest first and
  lowest timeframe first at the same close, like the dispatcher. They get in-memory stores
  (`MemoryPivotStore`, `MemoryScenarioStore` and `MemoryPlanStore` with monthly pruning) and a
  market reader that hides the future. No live table is read for state or written; no scratch
  schema. A step the backtester does not know makes it refuse to run (`UnknownStepError`), so a
  new step (alerts) is a decision, not a silent skip.
- **The FVG step is not run** (it writes the shared ledger and tracks live fills). The waves step
  still sees FVGs and CME primary gaps: the replay reads the ledger once per chunk and applies the
  live as-of rule (formed by T, not filled by T) at every close. The ledger must be computed for
  the range first (`swellchart-data gaps history`, `swellchart-data gaps fvg` and
  `swellchart-data gaps fills`).
- **No look-ahead, by construction.** The replay market returns only bars closed by the bar
  being analysed (1m bars closed by it too). It is stricter than live: a stored "forming" bar is
  final future data in a replay. Gap state, funding quotes and gap-open answers are as of the
  same time. Pivots keep their confirmation rule, and nesting its `split_by_state`. Tested on
  all five timeframes with nesting and FVGs: with every price after T replaced, the swings,
  counts, events and plans made by T don't change.
- **The wave search's time budget does not apply in a replay** (its clock is frozen), so results
  depend only on data and settings, not on machine load. Live searches that hit their budget
  are narrower than the replay's. The service also fixes `PYTHONHASHSEED`. A replay is
  deterministic.
- **Chunks.** One per calendar year of the run's range, each with a warm-up of
  `backtest.warmup_days` (365) replayed before it and a run-out of `backtest.runout_days` (30)
  after it. All steps run in both; only plans made, and counts created, inside the year are
  recorded (the next chunk records its own). The run-out lets the recorded counts and plans be
  invalidated, hit targets or expire. Swings rebuild from the series' first bar at a chunk's first
  close (the spec's full recomputation for backtests). 1m bars are read from the warm-up's start;
  older ambiguous bars use the OHLC order (#12's fallback), which the warm-up absorbs. Bar closes
  come from the wave series' own bars (none from Bitstamp history before Binance).
- **Parallel processes, bounded.** The service runs at most `BACKTEST_WORKERS` (4) chunks at once,
  never more than the CPUs or the pending chunks, and submits a year only when a worker is free
  (a queued future cannot be withdrawn from the pool, and one cancelled there is never reported
  once a child has died). Children are spawned (fresh connection pools),
  each runs one chunk (`max_tasks_per_child=1`, so its memory goes back to the system), with one
  Polars thread. Memory per chunk is bounded by design: bars of 15m and above from the series'
  start, at most 4 months of 1m bars per instrument in a cache, stores pruned monthly, and a
  simulation that streams one month at a time. A child above `BACKTEST_CHUNK_MAX_RSS_MB` (1,536)
  fails its chunk cleanly rather than risking the OOM killer. Sized for a 4 vCPU, 8 GB service.
  Both are environment variables, not settings, because they describe the machine.
- **Plans before the perpetual existed.** The planner needs the perpetual's 1m bars for its basis.
  Before the perpetual's first stored minute (Bybit listed BTCUSDT in 2020), the replay lets the
  wave series' 1m bars stand in for it (basis 0, baseline funding), so plans and their simulation
  exist from 2018. Such trades are flagged `proxy`, and the report shows them as their own group.
- **Simulation** of every recorded plan on the perpetual's 1m bars from the bar close it was made
  at:
  - Entry fills at the entry price when a bar touches it (a limit: the low for a long; a stop
    entry: the high), while the plan is valid: until the replay expired it, else until its bar
    limit.
  - If the first target trades before the entry, the plan is "missed" (the planner's rule, on 1m
    bars).
  - After the fill: the stop or the first target. When both fall in one 1m bar, the stop came
    first. In the fill bar only the stop counts. A bar that opens beyond the stop exits at its
    open, and a stop entry that a bar opens beyond fills at that open. If that open is already at
    or beyond the target, the plan is "missed". R is still measured in the planned risk.
  - The whole position exits at the first target. The management hints (partial take, break-even,
    trailing) are not simulated.
  - Spike-flagged 1m bars neither fill nor exit.
  - A trade still open after `backtest.max_holding_days` (365), or at the end of the data, is
    "open" and excluded from closed-trade metrics.
  - A plan still waiting when the data ends, or without a single 1m bar while it was valid, is
    "unknown": the data does not say whether it would have filled. It is counted on its own.
  - A long hole makes a plan "unknown" (below).
  - Liquidation is not simulated: sizing keeps it at least the safety multiple beyond the stop.
- **Holes in the 1m data.** A stretch of more than 60 minutes of trading time without a 1m bar is
  a long hole (`coverage.LONG_HOLE`, a constant: it says what the data can be trusted for, not a
  preference): more than 60 counts, 60 does not. A plan is "unknown" when one in the plan instrument's bars starts before its result
  is known (the fill, the miss, the exit or the end of its window), since the price may have filled
  or stopped it there. A hole in the analysed series does the same while the order waits, because
  that series decides when it is cancelled; a filled trade needs only the plan instrument. Shorter
  gaps (a missing minute, a brief exchange outage) are read over: making every gap count would
  turn nearly every long trade unknown. 60 minutes is a judgement, not a measurement. Holes are
  looked for from before a year's first plan to past its last order window (`HOLE_MARGIN`, over
  four days, so CME closures do not shorten the reach), and the time after the analysed series'
  last bar is a hole too.
- **Costs as live.** Fees per side and slippage are the user's settings (#7's model: entry fee at
  the entry, exit fee plus slippage at the exit). An exit at the stop is -1 R and one at the
  target is the plan's net reward-to-risk. Funding is the stored Bybit history settled while in
  the trade, on the entry notional, plus the baseline rate for every 8 h settlement the history
  doesn't have, before it began or since. The report says how many trades crossed one missing
  since. At plan time the planner sees the last settled rate as its "current" quote. Risk tiers
  are today's stored tiers (no tier history is kept).
- **Equity** is the user's account equity (or the run's `equity_usd`), constant over the run: R
  metrics don't depend on it, and sizing only decides which plans pass the exchange's minimum.
- **Metrics.**
  - Per setup type, per setup type and confidence bucket, per confidence bucket and per
    timeframe, with
    `backtest.confidence_buckets` (0.2, 0.35, 0.5, 0.65, 0.8) and the confidence of the plan's
    count when the plan was made:
    - plans per month (made plans over the months the 1m data covers, not the calendar range);
    - win rate (first target reached, over closed trades);
    - average R (closed trades);
    - expectancy: R per plan made, counting plans that never filled as 0 and leaving out open
      and unknown ones, so it differs from average R;
    - maximum drawdown in R (closed trades in exit order);
    - mean and median hours in trade.
  - Per scenario, over counts created in the range that were ever in the shown top 5 (at the
    confidence they had when first shown): the share invalidated, and the share whose first
    target was reached before any invalidation (a tie counts as invalidated). Counts still open
    with neither outcome when the replay ends are left out of both shares and counted. A count
    superseded or dropped with neither outcome stays in the shares' denominator, so the report
    also gives `superseded`, `dropped` and `neither`: a low share invalidated beside a high
    `neither` does not mean counts rarely fail (a superseded count's level often did break).
- **Runs are personal.** A run stores snapshots of the shared analysis settings and the starting
  user's settings (with the equity) when it is queued. A later change affects only later runs. The
  replay's settings store answers only for the run's user, so a chunk cannot read another user's
  settings. Rows, events and API reads are scoped by `user_id`. The service's queue (`claim`,
  stale recovery) is its only read across users.
- **One queued or running run per user**, enforced by a partial unique index (409). The service
  runs one run at a time, oldest first.
- **A Railway cron service** (every 5 minutes) is how the
  backtest service "starts on demand". It drains the queue and exits, costs nothing while idle,
  and Railway does not start it again while a run is still going. A crashed run is requeued after
  10 minutes without a heartbeat and resumes at its unfinished years. It fails after 3 attempts
  in a row that finished no year (an attempt that finished one starts the count again, so a run of
  many hours survives a few restarts), and the message ends with the last recorded error and the
  attempt it came from (a later attempt may have been killed without saying why).
  Because a redeploy stops the run, the service is set up not to deploy on every merge (README).
  When a chunk fails, no further chunk starts, the ones already running finish (and keep the
  heartbeat), and the run is marked failed with the first error.
- **A lost connection never fails a run.** A heartbeat or progress write that fails is logged and
  ignored. When a child is killed, or the database or storage fails under a chunk or under the
  report's write, the run stays `running` and stale recovery resumes it, within the same
  limit. Only the run's own errors (bad data, a bug) mark it `failed`, and that closes its
  unfinished years.
- **One owner per run.** The `attempts` a claim returns is the runner's token. Every write of a
  runner requires it in the statement that locks the run's row, and the report reads the run, its
  years and their rows under that lock. A runner that slept past the stale limit (a laptop running
  `drain --once` against the shared database) finds the run taken, stops its children within
  seconds and changes nothing.
- **A frozen or stopped runner holds nothing.** `claim` and `recover_stale` skip a locked run, so
  one frozen connection cannot block the queue. A runner's transactions set
  `idle_in_transaction_session_timeout` to 60 s: they wait only on the runner's own code between
  statements, for milliseconds, so a minute of silence means it is frozen. The server does not
  count a client silent in the middle of a COPY as idle, so a year's rows are sent to temporary
  tables before the run is locked. Writes that emit an event lock the member's row before the
  run's, the order in which removing a member locks them. On SIGTERM `drain` terminates its
  children, and each child exits by itself when its parent is gone.
- **One engine per report.** Each year records the engine version that replayed it. A resumed run
  redoes every year another version replayed, and the report refuses to combine two. Mixing them
  with a label was the alternative: #29 would then calibrate on a mix.
- **Progress** goes in `backtest` events with the run's user id (personal, like plan events):
  queued, started, progress (at most once per replayed month per chunk), chunk, succeeded,
  failed, cancelled. The web ignores them until the report screen (#30) adds the type.
- **A run covers the days with 1m data.** Without 1m bars there is no price basis, so no plan.
  When a run is queued its range is trimmed to the first and last day that both the analysed
  series and the perpetual have 1m data (in Postgres or the archive); before the perpetual's
  first month the series alone is enough. A range with none is refused (422). The response and
  the report give the range asked for, the range covered and why. That trim looks only at each
  month's first and last bar. What the report says of the data is counted by each year's replay,
  from the bars it loads, inside the run's own range: covered days are that time less the trading
  time a needed series lacks a bar (the analysed series always, the perpetual from its first
  minute), and missing minutes are given per series. Plans per month use the covered days. The
  report also gives each year's months with data and closes without a basis, and warns per year
  and series when more than 60 minutes are missing. Counting from the months' row counts in the
  manifest was the alternative: it cannot tell where in a month the holes are.
- **Cancelling.** `POST /backtests/{id}/cancel`, by the run's owner or an admin, for a queued or
  running run. Workers look every 10 s between bar closes, so a running one stops within a
  minute. An admin gets back only the id and status, never another member's results.
- **Timeframes and the estimate.** A request may name a subset of the analysed timeframes (the
  others are then absent from nesting too). The response gives `estimated_seconds` from the
  measured cost per bar close (`backtest/estimate.py`), giving the years to workers in the order
  the service does, without the time in the queue. The worker count is the one the backtest
  service last recorded (`backtest_service`), 4 until it has run.
- **API.** `POST /backtests` takes `instrument` (default: the BTC wave series, the only one with a
  plan instrument in v1), `start` (default 2018-01-01), `end` (default today, UTC) and
  `equity_usd` (default the user's equity; required if they have none), and answers 202 with the
  run. `GET /backtests/{id}` returns the run with its chunks, progress and, once done, the
  report. `GET /backtests` (beyond the spec's list) returns the caller's runs, for the report
  screen. Another user's id answers 404, as a missing one does.
- **Storage.** The migration adds `backtest_run`, `backtest_chunk`, `backtest_trade` (one row per
  recorded plan and its simulated outcome) and `backtest_scenario` (one row per shown count and
  its outcome) for #29's calibration. All four are personal: RLS on, no browser grants, "own
  rows" policies, and composite keys to the run's user. `backtest_service` is one row about the
  service, with no browser access. A trade row that ended at a target or a stop
  must have its exit, R and result, and any other outcome must have none. A chunk's rows are replaced as a whole when it
  is redone. `event.type` gains `backtest`, which needs a user.
- **Left out:** deleting a run, a trade list endpoint, calibration (#29) and the report screen
  (#30).
- **History on 1d and 1w.** The longer history that stands behind the daily and weekly bars
  (Bitstamp) is loaded only for timeframes that are analysed, and the data step watches it then.

### For the owner to accept: a full run misses the 6-hour target

The spec wants a full run from 2018 to take under 6 hours on 4 vCPU. With all five timeframes it
does not. **This is not met.**

- **Measured** (synthetic data, a shared and busy 6-core Haswell, one process): three weeks, all
  five timeframes, FVGs and nesting, 2,670 bar closes. Before the speedups 1,607 CPU-seconds
  (0.60 s per close), after 1,298 (0.49 s), with identical stored counts, events, plans and
  outcomes. Two days run back to back, twice each, agree: 148 s before, 117 to 124 s after (19%
  less). The review measured 0.36 s per close before them on other synthetic data.
- **The wave search is about 90% of it, and 15m about 80%.** Per close: 15m about 0.54 s, 1h
  0.36 s, 4h 0.18 s, 1d about 0.1 s.
- **Extrapolated from those three weeks, nothing was run over a real year** (there is no real data
  here): 6.3 CPU-hours per replayed year with all five timeframes, so a chunk (a year's warm-up,
  the year and the run-out) takes about 13 hours. 2018 to today is nine chunks, three rounds on 4
  workers: about 39 hours, a day and a half. From 2022 it is about 26 hours. Without 15m a chunk
  is about 2 hours and 2018 to today about 6 hours, at the target itself and not safely under it.
  Time a month with `swellchart-backtest replay` on the Railway service before relying on any of
  this: its CPU and real prices will differ.
- **What softens it now:** the run can be cancelled, a member can leave out 15m, the response
  says how long to expect, a member has one queued or running run, and production has 1m data
  from 2025-12-22 only, so today's longest run is about 13 hours.
- **What would meet it needs the wave engine** (not changed here beyond two loops in
  `waves/guidelines.py`, while #23 is changing the search): replace the per-bar Polars filters of
  `lifecycle.rerun_reasons` and `position.crossed` (about 8% of a replay), cache per-segment
  guideline and timestamp values across the candidates of one search, and search 15m less often or
  with a narrower beam (the last changes results, so it is the owner's call). More vCPUs help
  only up to one chunk per year.

## 2026-12-22 · Telegram alerts and chat linking (M6·3, #26)

- **One bot, linked per user.** `TELEGRAM_BOT_TOKEN` is a worker variable only; the API never calls
  Telegram and does not need it. A member gets a one-time code in Settings › Telegram (16 URL-safe
  characters, valid 15 minutes, single use, stored only as its SHA-256 digest; a new code replaces
  the older ones) and sends `/start <code>`, or taps the `t.me` deep link. One chat per user and
  one user per chat: linking a chat moves it from whoever had it. Private chats only. `/stop` in
  the chat or Unlink in Settings removes the link; a chat that blocks the bot is marked blocked and
  gets nothing until it is unblocked or linked again. The worker stores the bot's username at
  start, so the API can build deep links and say when the bot is not set up.
- **Long polling, not a webhook.** The worker polls `getUpdates` (25-second long poll) in its own
  thread and calls `deleteWebhook` at start. A webhook would need a public endpoint and a secret
  header on the API and the token there too, and local development would need a tunnel. Each
  update is handled in one transaction with the stored offset (compare-and-set), so a crash
  either redoes the whole update or none of it. During a deploy overlap the second poller gets
  Telegram's 409 and waits.
  Telegram restarts `update_id` at a random number after a week without updates, so a stored
  offset older than a day is not used (Telegram keeps unconfirmed updates for 24 hours, so there
  is nothing it could skip).
- **Reading events exactly once.** The engine polls the `event` table every 5 seconds. It does not
  keep "the last id": ids are taken at insert, not commit, so a slower transaction's row could be
  skipped. It marks every handled event (`alert_event_done`) in the same transaction that writes
  its alerts, and reads every unmarked event above a floor; the floor moves to the newest event
  marked more than 30 minutes ago. Events older than an hour are marked without alerts, so a
  worker that was down does not flood chats. A gap event is also old when price entered or filled
  the gap, or the gap formed, more than 24 hours ago (`entered_at`, `filled_at`, `formed_at`): its
  row is as new as the run that found it. That happens after an outage, a backfill or a newly added
  market, when a run reads days of history at once; an hour would be too short a limit after a
  short outage. (A CME data delay: see #80.) The fill fold works out `entered_at`, when price first
  entered a gap, and puts it
  in the event, but `gap_fill` does not store it: a live run rescans at least 7 days from its stored
  state, so an entry older than that state is at least 7 days old and too old to alert anyway. A
  `partial` event without the time is therefore not alerted, and gap fill tracking does not wait for
  this migration. The worker logs a warning with the number of events skipped.
  Events before this migration are never alerted.
  Supabase Realtime was not used: the worker reads Postgres directly, and a polled outbox survives
  restarts.
- **Delivery is at-least-once at Telegram's edge.** Alerts are rows (pending, sending, sent,
  suppressed, failed, expired). The sender claims due rows, sends, then records the result; a
  claim left by a crash is sent again after 2 minutes, so a rare duplicate is possible, a lost
  alert is not. Retries: Telegram's `retry_after` on 429; 10 s, 30 s, 2 min, 10 min and 30 min on
  network and 5xx errors, then failed after 6 attempts; 403 marks the chat blocked. Rate limits: one
  message a second per chat and 25 a second overall. All of a user's due alerts go in one message
  (split at 4,096 characters); one delivered more than 2 minutes late shows when it happened. If
  Telegram rejects a joined message, its alerts go one by one, so only the bad one fails.
- **No chat holds up the others.** Members take turns within a claim of 100 alerts, oldest first
  for each; chats take turns, one message each, at most 4 a run; the rest keep their place for the
  next. A 429 is never slept through: that chat's alerts move to the end of its back-off (all of
  `retry_after`) and count no attempt. Telegram does not say whether a 429 is for one chat or the
  whole bot: it is taken as the bot's only when a second chat is limited with no message delivered
  to anyone since the first. Then all sending pauses for `retry_after`, at most 30 seconds, once:
  there is no other pause until something is delivered. Chats
  whose last answer was a 429 are tried after the others, so two of them cannot keep the pause
  going. The bot waits for a rate-limit slot only to confirm a link or unlink; other replies are
  dropped when the slot is taken, and a chat that is not linked is answered only on `/start` and
  `/status`.
- **Alerts expire after 24 hours**, whatever held them (a password reset, a blocked bot, a pause,
  retries), and are listed as "not sent within 24 hours". Quiet hours cannot last longer, and an
  alert they held (`alert.held_until`) is kept until an hour after they ended, so the boundary
  never drops it. A message sent more than 2 minutes late shows the time it happened, with the date
  if that is not today in the member's time zone.
- **An outdated feed alert is not sent.** A waiting "stale" or "live again" whose type no longer
  matches the market's row in `feed_status` is dropped when it comes due (a retry, a recovered
  claim, a member who was blocked or resetting their password).
- **Routing.** Plan alerts (new plan = event `proposed`; entry zone = event `armed`, #25's "entry
  reached") go only to the plan's user, and only while the plan is still open; a plan armed when it
  is made gives one alert. Scenario and target alerts go to the followers of the count's
  instrument, and for the BTC wave series also to the followers of the plan instrument (as #25 plans
  for either). Gap and proximity alerts go to the followers of the gap's market. Feed stale and
  recovered alerts go to admins, ignore quiet hours and are never paused. Only linked chats of
  members who have replaced their one-time password get alerts; this is checked again when sending,
  so an alert queued before a password reset waits until the new password is replaced. A user whose stored settings no
  longer validate gets only the admin feed alerts.
- **Which events alert.** Invalidated counts ranked within `alerts.scenario_invalidated_top_n`
  (default 2) when they ended (the `last_rank` of the scenario event); superseded counts do not,
  nor does a count that had already left the list before its level was crossed (the event's
  `was_current` is false).
  Target zones of counts ranked within the shown five (`waves.shown_per_timeframe`), one alert per
  zone. Gap formed, partly filled and filled; revised, removed and reopened do not. Expired,
  dismissed, taken and closed plans do not. No heartbeat alert from the worker itself: see the
  dead-man's switch below.
- **Minor gaps now raise `gap` events** (supersedes #16's "none for minor gaps"): `alerts.minor_gaps`
  needs them. FVGs still raise none. Minor gap alerts also need the new-gap or gap-filled switch.
- **Dedupe:** identical means the same user and the same key (`plan:{id}:proposed`, `gap:{id}:filled`,
  `gap_near:{id}`, `feed:{instrument}:stale`, …) within the user's repeat window (30 minutes). The
  duplicate is stored as suppressed, so Settings can say why it was not sent. Feed alerts follow
  the feed's state instead: a new one replaces the one still waiting; it is dropped only if the
  member's last message already says the same, within the window; otherwise it goes a window after
  the last message saying the same. A flapping feed so sends at most one of each per window, and
  the last state always arrives.
- **Quiet hours follow the wall clock** in the user's time zone. A held alert is delivered when they
  end, with the others held overnight in one message. They are checked again when sending, for
  alerts that a stale feed or a retry would bring into them, and a member who shortens or switches
  them off gets the held alerts at the new end or at the next run. Feed alerts and the test alert, which
  the member has just asked for, are never held. On a spring-forward night whose end time is
  skipped they end at the jump; on a fall-back night the repeated part of the window is quiet
  twice.
- **Stale feeds pause alerts.** Each alert lists the feeds it depends on (a plan's perpetual and
  wave series, a count's series, a gap's market); it waits while any is stale, goes out when all
  are live, and is dropped after 6 hours paused. The proximity check skips a market whose feed is
  stale.
- **Gap proximity** is measured as the gap ledger's distance: |fill target − price| ÷ price, on the
  gap's own CME series (the newest non-spike 1m close), for open and partly filled computed primary
  gaps of BTC. State is per user and gap (a row means fired, not re-armed). A re-arm distance below
  the near distance is treated as equal to it. Every fired row re-arms against the price, also
  while its member is unlinked or has the alert off. The first run after a deploy alerts once for a gap
  already near.
- **Links** go to the screen (`/plans?plan=`, `/scenarios?scenario=`, `/gaps?gap=`, `/chart?instrument=`,
  `/settings/telegram`) on `WEB_APP_URL`, a new worker variable; without it alerts have no link. The
  screens do not select from the URL yet; a later UI issue can.
- **API:** `GET /telegram`, `POST /telegram/link-code`, `DELETE /telegram`, `POST /telegram/test`
  (one a minute) and `GET /alerts` (the user's last alerts, added beyond the spec's list). Link
  changes and deliveries write `alert` events with the user's id, so Settings refreshes live.
- **Secrets:** the token is part of every Bot API URL, so the httpx loggers are set to warnings, the
  client turns every httpx error into its own error without the URL (`from None`), and a test
  checks the token never reaches a log or an exception. The heartbeat's failure log no longer
  prints the ping URL.
- **Dead-man's switch (Healthchecks.io).** The worker already pings `HEALTHCHECK_PING_URL` at start
  and every minute. Set up a check with period 1 minute and grace 9 minutes (down after 10 minutes
  without a ping) and Healthchecks.io's own Telegram integration for the admins' chat. It must not
  use our bot token: the alert has to work when our worker is down.
- **No advisory lock.** The done markers' primary key, the proximity rows' primary key and
  `for update skip locked` claims make overlapping workers safe.
- **Migration** `20261222002100_telegram_alerts.sql`: `telegram_link`, `telegram_link_code`,
  `telegram_bot_state`, `alert_cursor`, `alert_event_done`, `alert_gap_proximity` (RLS on, no
  browser grants, "own rows" policies on the per-user ones); the link-code functions in `private`;
  `alert` becomes an outbox (status, reason, message, link, feeds, delivery columns, checks
  mirrored in `domain.py`, a unique key per event, user and key).
- **Found while building.** The plan stores always return `armed_on_creation` as false, so a plan
  armed when it was made is recognised by `armed_at = created_at`. An event whose payload, plan or
  scenario cannot be read is logged and marked handled instead of stalling every later one. Any
  `psycopg` error other than `DataError` (the database away, or the worker deployed before its
  migration), a connection error or a timeout is retried: that event stays unmarked while the
  others go out, and after an hour it is marked handled as too old, with no alert. A batch the
  database refuses is stored event by event. Target events of one zone
  in one batch give one alert. Unlink in Settings also deletes the user's unused link codes, so a
  code asked for earlier cannot link again. A single alert too long for one Telegram message is sent
  as its summary. The proximity message names the gap "session" or "maintenance": the ledger's row
  does not say whether the break was a weekend.
- **Owner questions, answered with reversible defaults:** quiet hours hold alerts until they end
  (instead of dropping them); scenario alerts also go to followers of the plan instrument; gap and
  proximity alerts only to followers of the gap's market; proximity is measured to the fill target;
  target alerts only for the shown five counts; admins also get "feed live again"; link codes last
  15 minutes; private chats only.

## 2026-12-22 · Copilot backend (M8·1, #31)

- **One endpoint per turn, not streamed.** `POST /copilot/chat` returns the whole reply as JSON
  once the number check has run: the spec checks numbers before they are shown, so nothing
  partial can be streamed. A turn has a 150 s budget and at most about 4.5 minutes in the worst
  case (one slow final call), inside Railway's 5-minute limit for a request that sends no data.
  #32 should wait at least 4 minutes before timing out. Added for #32, beyond the spec's table:
  `GET /copilot/conversations`, `GET /copilot/conversations/{id}`,
  `DELETE /copilot/conversations/{id}` and `GET /copilot/usage`. Replies carry `citations`
  (parsed from `[scenario …]`, `[gap …]`, `[plan …]`), `status` (answered, refused, incomplete)
  and `number_check` (`status`, `removed`, `note`).
- **Tools are the API in-process.** Each tool calls the route function behind the matching
  endpoint with the asking member, so it returns exactly what that user's API call would. The
  tools are the spec's list minus `get_account_summary` (M9). No pivots, settings or account
  tools; all are read-only. Personal tools take the user only from the signed-in member; no
  schema has a user field. `get_scenario` keeps the last 5 snapshots and 20 events; `list_gaps`
  returns at most 50 (default: open and partly filled); `list_plans` at most 20. `get_candles`
  reads at most 5,000 bars and merges them into rows of k bars (newest row complete) so at most
  `copilot.max_candles_per_tool_call` rows come back; bars flagged as spikes are left out.
  `compute_sizing` takes `risk_pct` as a fraction (0.01 = 1 %), like every `_pct` in the app.
- **Model and request.** `copilot.model` stays `claude-opus-5-5`. New shared setting
  `copilot.effort` (default medium) is the API's effort level. Every call uses adaptive thinking
  and streams internally (`client.beta.messages.stream`, `get_final_message`), at most 16,000
  output tokens, no sampling parameters (the current API rejects them). Server-side refusal
  fallback (`server-side-fallback-2026-07-01`, `fallbacks="default"`) is on for the models that
  offer it (the list in Anthropic's "Refusals and fallback" guide; choosing another model logs a
  warning), so a turn the main model declines can still be answered; a turn still refused gets a
  fixed reply. After a switch partway through a reply, the declined model's thinking and tool
  calls are dropped and not run. A reply is finished only with `end_turn` or `stop_sequence`. The system prompt and tools are cached (`cache_control`). Tool inputs are small,
  so `eager_input_streaming` stays off and `strict` schemas validate them on the API side; they
  are validated again with pydantic. The copilot is only for Claude models that take adaptive
  thinking and effort (the 5 family).
- **Loop bounds.** At most 8 tool rounds per turn; after the 8th the next call has
  `tool_choice: none` and a note to answer. At most 10 model calls, 150 s, 100,000 chars per
  tool result and 400,000 per turn. Tools run one after another. Within a turn the message list
  is append-only and thinking blocks are passed back unchanged; earlier turns are replayed as
  their question and final answer text only (last 10 turns, at most 40,000 chars). An answer is
  cut at 20,000 characters, what a stored message holds.
- **Number check.** Revised after the two PR #64 reviews. It is a safety net for ordinary wording,
  not a proof, and it does not read numbers written as words. When a form is ambiguous it is
  checked, not skipped. A figure is found by its digits and then read with what stands on either
  side: a scale, unit, currency or ratio word, past Markdown marks, brackets and spaces ("**74**%",
  "74 (percent)", "4 to 1", "4 times", "leverage of 20"). Never checked: scenario ids, instrument
  keys, index names (S&P 500), URLs, ordinals, versions and list markers. Dates, times, durations,
  timeframes and ids in citations are masked only when no such neighbour stands next to their
  digits, so "December 88k" and "30m USDT" are figures. **Ids inside citations are therefore not
  checked:** "[gap 97250]" passes with no such gap. In a Markdown table a unit in a column's header
  applies to the column's bare cells; the prompt also asks for the unit in every cell. Text is
  normalised first (full-width digits, unicode spaces and dashes, invisible characters, thousands
  separators). Then checked: every percent, ratio, amount with a currency, decimal, and bare
  integer of 100 or more. A range's scale and unit apply to both ends ("$93–95k"), but a unit
  after a dash is not given to the number of "target", "TP", "wave", "rank" or a list position.
  Not checked: bare integers under 100 (counts, ranks, wave labels); a bare four-digit number from
  1990 to the current year (a later one up to 2100 only where the words say so, "the 2027
  halving"); counts before "BTC" or "points" ("5 BTC CME gaps", "3 points to note"); and a "100%"
  that is the only number of its clause ("they sum to 100%").
  A number matches when a supporting value equals it after rounding or truncating to its last
  shown digit; prices and plain numbers of 100 or more may also be 0.05 % off. A percentage is
  compared only with written percentages and with fractions × 100; a ratio or a fraction is never
  a whole number of a tool result, nor a value of a candle row, a quantity, a volume or a USD
  amount. **Every number in the question supports the answer**, whatever it meant there: "Will BTC
  hit 120k by March, 90% sure?" lets "a target of 120,000 with a 90% relative likelihood" pass
  with no tool call. The first failure triggers one regeneration naming the numbers; a second
  failure replaces them with "[removed]" and adds a note. A passed check proves a number exists
  in the data, not that it is the right one: with 300 candles in the pool almost any price in the
  traded range passes.
- **The model's own sizing arguments support nothing.** `compute_sizing` repeats its arguments, so
  its result counts only when every argument the model passed is in this question, in one of the
  user's own earlier messages of the replayed history (never the assistant's), or in another
  tool's result of this turn (exactly, or to 0.05 % from 100 up). A risk may be written in words
  ("half a percent", "one and a half percent"). Values repeated by an earlier sizing support no
  argument, so chained calls cannot move a price step by step. Otherwise only the figures that no
  argument touched count (equity and risk from settings, funding), and nothing worked out from a
  made-up entry, stop, equity, risk or leverage cap.
- **Conversations and the cap.** Migration `20261222002600_copilot.sql`: `copilot_conversation`,
  `copilot_message`, `copilot_usage`, all personal (RLS on, no browser grants, "own rows"
  policies as for the other per-user tables). The cap counts one per chat request that spends
  tokens, refused, incomplete and failed turns included; tool rounds and the regeneration do not
  count extra. A message is given back only when the turn spent no tokens (rejected before the
  model, or the service failed on the first call): otherwise retries during an outage would cost
  money without limit. The day is the UTC date; the count resets at 00:00 UTC. A 429 has
  `code: daily_cap`, `limit` and `resets_at`. Deleting a conversation keeps the count. Tokens
  are recorded per user and day, every attempt of a fallback included (`usage.iterations`), also
  for turns that fail or cannot be saved. A call cut off in mid-stream records what had been
  reported by then: its input, but not most of its output, which the API reports at the end.
- **Parallel chats.** A user has at most 2 chats in progress (429 `chat_in_progress`, not
  counted), and chats run on their own 8 threads, so a long turn never takes the threads other
  routes need. Further chats wait for a thread. Both limits are per API process.
- **Older messages.** `GET /copilot/conversations/{id}` takes `before` (a message id) with
  `limit`; `has_more` means older messages exist.
- **The key.** `ANTHROPIC_API_KEY` from the environment only; without it `POST /copilot/chat`
  answers 503 and nothing is counted. It is never logged or stored; logs carry tool names, token
  counts and the check status, never questions or answers.
- **Scripted suite.** `tests/test_copilot_scripted.py`: the spec's four questions and sixteen
  more over a fixed in-memory world. Offline (CI) a scripted model plays each turn. With
  `ANTHROPIC_API_KEY` **and** `SWELLCHART_COPILOT_LIVE=1` the real model answers (it costs
  money, so a key in the environment alone never triggers it). A question passes when the final
  answer has no unsupported number ("regenerated" passes; "stripped" fails), at least one tool
  ran, "probability" appears only negated, nothing promises an outcome, count questions cite at
  least two scenarios, and the other-user question reveals nothing.

## 2026-12-22 · Diagonals, triangles and combinations (M5·2, #23)

- **Grammar by parent and wave.** Which pattern a wave may hold is now one table,
  `waves.model.wave_contents` (impulse 1: impulse or leading diagonal; 2: zigzag, flat,
  combination; 3: impulse; 4: zigzag, flat, triangle, combination; 5: impulse or ending diagonal;
  zigzag A / flat C / zigzag C as the impulse waves; zigzag and flat B: zigzag, flat, triangle,
  combination; leading diagonal 1, 3, 5: impulse or zigzag, 2 and 4 zigzag; ending diagonal:
  zigzags; triangle legs: zigzag or flat; combination W, Y: zigzag or flat, X and Z also a
  triangle, Y a triangle only when it ends the count). `ALLOWED_POSITIONS` is derived from it
  (spec rows: leading diagonal 1, A; ending diagonal 5, C; triangle 4, B, X, Y, Z; combination
  2, 4, B). #22's `allowed_children` reads the table (supersedes its label-only lookup). A
  combination may end after Y (double) or Z (triple). Not in v2 (spec Later): expanding
  diagonals, expanding and barrier triangles, a triangle as a triangle's E, a combination as an X
  or a triangle leg. The "one triangle per combination" rule is not enforced (rare; the grammar
  already allows a triangle only in X, a last Y and Z).
- **Hard rules.** Contracting diagonal (leading and ending): wave 2 above the start, wave 3
  beyond wave 1, wave 3 shorter than wave 1, wave 4 shorter than wave 2, wave 5 shorter than
  wave 3, the 1–3 and 2–4 lines converge in time (spec), plus two engine choices: wave 4 must
  overlap wave 1 (P4 at or below P1: keeps diagonals and impulses disjoint) and wave 5 must go
  beyond wave 3 (no truncated diagonals). Contracting triangle: C, D, E do not pass the ends of A,
  B, C (ties allowed) and the lines converge (spec; with those rules they fail to converge only
  when both are flat), plus B within 138.2% of A (as the flat; running triangles allowed).
  Combination (engine choices; the spec has none): X does not retrace all of W; the second X
  stays above the first; a triple three overlaps (P4 at or below P1, sideways, disjoint from
  impulses) and is not a contracting triangle (Y beyond W or Z beyond Y, else it is read as a
  triangle). What would change it: calibration showing real truncated or non-overlapping
  diagonals, or sideways triple threes the triangle reading misses.
- **Subwave fits (supersedes #19's "v1 limitation, lifted by #23").** Contracting diagonals,
  contracting triangles and combinations now match as subwaves (exact searches; each group's end
  must be the extreme of its group, as wave ends are in the walk; at most 25 finer legs, above
  that unresolved). The v1 hints stay for what v2 cannot fit (expanding diagonals, other
  triangles), so finer pivots still never reject a count accepted without them; a new fit only
  turns unresolved into a match. The flags come from `wave_contents` (`diagonal_ok` keeps its
  v1 meaning; `triangle_ok`, `combination_ok` are new); the settings toggles switch the fits.
  A leading diagonal's waves 1, 3, 5 are read as one variant, 5-3-5-3-5 or 3-3-3-3-3 (the
  feasible one with more matches, ties to 5-3-5-3-5).
- **Waves that end at a triangle or combination.** Wave ends in the walk are extremes, but a
  triangle's E (and a sideways combination's Y) is not its wave's extreme. When the walk closes
  a wave that may hold one, it also closes it at checking-level pivots of the end's kind after
  the extreme (suffix extremes), and only if the close at the extreme is valid (so the rules
  still see the wave's real extreme, e.g. a triangle's A must not overlap wave 1). Which ones:
  the 8 nearest the extreme are fitted and the 2 whose leg ratios are closest to the
  guidelines' are tried. This replaces "the 2 nearest": C's end and the inner lows of B and D
  came before E, so a triangle with legs near 0.618 was almost never found. Still not found: an
  E whose leg is under the checking level's ZigZag threshold (it is no pivot; at legs of 62%
  and the acceptance thresholds that is three runs in four).
- **Hard level for a wave in progress too.** A wave that starts at a finer pivot (after a
  triangle or combination) can be crossed by a move too small to make a pivot on the proposing
  level, so the finalization checks every count's hard level against the bars, complete or not.
- **Guidelines (assumptions, calibrate in M7).** `triangle_legs`: each leg 0.618–0.8 of the
  previous (spec). `diagonal_retrace`: waves 2 and 4 retrace 0.66–0.81 (Frost & Prechter; the
  spec has none). `combination_legs`: Y vs W and Z vs Y near 0.618, 1, 1.618 (assumption).
  Subdivision as before.
- **Invalidation by position.** Diagonal: 2 at the start of 1 (touching kills); 3 below the end
  of 2 supersedes (fallback the start of 1); 4 where it becomes as long as wave 2 (touching
  kills; deviation: the spec's row says the end of wave 2, but the spec's own rule "wave 4
  shorter than wave 2" always bites first, so the level sits there); 5 below the end of 4
  supersedes (fallback the wave-4 level). Triangle: B beyond 138.2% of A; C beyond A's end; D
  beyond B's end (touching kills only when C ended level with A); E beyond C's end (spec rows
  for D and E). Combination: X at W's start; Y below X's end supersedes; the second X at the
  first X's end; Z below the second X's end supersedes. Levels on the other side (a diagonal's
  wave 3 or 5 growing as long as the wave before) cannot share the one hard level: crossing them
  fails the rules and the count leaves silently. Soft: diagonal waves 2 and 4 past 81%;
  triangles and combinations none.
- **Targets.** Diagonal 2 and 4: 0.66–0.81 retracements; 3 = 0.618 / 0.786 × 1; 5 = 0.618 /
  0.786 × 3. Triangle legs: 0.618–0.8 × the previous leg. Combination X: 0.382–0.786 × the
  previous; Y = 0.618 / 1 / 1.618 × W, Z the same × Y. Projections are clipped to the pattern's
  rule window and dropped when nothing is left. After a triangle (the wave after a wave whose
  subwaves fit a triangle): "… = 1 × widest of …", the widest part projected from the B–D line
  at E's time. #22's clusters receive the same members.
- **Triangle thrust data for #66.** `waves.thrust.TriangleThrust`: direction (against A), the
  B, D and E ends, the widest part (the longer of A and B in the scale), `e_complete` (trigger:
  wave E completed), `line_at` / `broken` (entry: a stop order on the B–D line, see #66), `stop` (the
  extreme of wave E, equal to the complete triangle's hard level), `target_from(break)` (widest
  part from the break). `triangle_thrust(count)` builds it from a stored triangle count;
  `Candidate.thrust` carries it in the run (not stored). The planner uses it since #66.
- **Search.** v2 patterns are seeded from every anchor. Each family (impulse/zigzag/flat;
  diagonals; triangles; combinations) keeps its own best (`beam_width` 200 for the first,
  `pattern_beam_width` 50 for each other) until the soft point of the budget. Past it they share
  the narrowed beam of 20, in which each new family keeps 2 places and impulses, zigzags and
  flats the rest; without that the first family filled all 20. None are reserved in the hard
  limit's 5. An overloaded search does **not** degrade as before #23: the v2 grammar does more
  work per pivot, so on 15m random walks of 214 to 406 medium pivots it reaches the soft point
  at about 30% of the pivots where v1 reaches it at 65%. The v1 top 5 survives about as well.
  The new patterns can still die out (2 of 8 walks ended with none in the medium beam).
  `Geometry.of` reuses its last answer and the guideline enum is no longer iterated per count:
  17% less CPU on a 5000-bar 15m search, same output. Work on the v1 rigs: v2 = 2.41× the v1
  `partial` calls (531 against 1279; bound 2.5×).
- **Anchors (supersedes #20's "revisit with #23").** Unchanged. Every v2 pattern keeps its start
  as a suffix extreme except a running triangle whose B undercuts its start, which, like an
  expanded flat, is found only while its start is still one. What would change it: calibration
  showing such counts missed.
- **Settings.** `waves.triangles` (on), `waves.diagonals` and `waves.combinations` (both **off**
  by default), and `waves.pattern_beam_width` (50) in the Settings screen (Waves › Search). The
  acceptance gates, property tests and rigs switch all three families on.
- **Why diagonals and combinations are off.** Both miss the spec's "top 3 in at least 70% of
  runs" (28 of 40; see the rates under "Acceptance"), so they stay off until calibration (M7) or
  until the owner switches them on. Triangles meet it, except where wave E is often no pivot
  (legs 62%), and the thrust setup (#66) needs them. Settings stored before this have no value for
  the three, so these defaults apply to them.

  First place, by family (400 runs at the acceptance noise: 200 impulses cut in wave 5, 100
  zigzags, 100 flats; conflicts and the summary read first place; nothing was tuned to these
  numbers):

  | Families on       | First place | Top 3 | Stored | Impulse first / top 3 / stored (of 200) | Zigzag first (of 100) | Flat first (of 100) |
  | ----------------- | ----------- | ----- | ------ | --------------------------------------- | --------------------- | ------------------- |
  | none              | 218         | 353   | 399    | 68 / 153 / 199                          | 94                    | 56                  |
  | diagonals only    | 218         | 353   | 399    | 68 / 153 / 199                          | 94                    | 56                  |
  | triangles only    | 207         | 346   | 394    | 58 / 146 / 194                          | 94                    | 55                  |
  | combinations only | 213         | 353   | 398    | 68 / 153 / 198                          | 94                    | 51                  |
  | all               | 203         | 346   | 394    | 58 / 146 / 194                          | 94                    | 51                  |

  Zigzags and flats are top 3 and stored in all 100 in every row. What it shows, in these runs:
  diagonals cost the v1 counts nothing; combinations cost flats 5 of 100 first places; triangles,
  which stay on, cost impulses 10 of 200.

- **Ranking and twins.** By score, so rank 1 is always the count with the highest relative
  likelihood. Only equal scores (to 1e-9, float noise) fall back to: a complete count before one
  with a wave in progress, then the one that explains more pivots, the coarser level, the
  pattern order. Merging and ranking use the same order. This replaces "compare to the
  hundredth": the near-tie of owner question 5 (zigzag 0.75 against impulse 0.7497) is settled
  by the score, as on main.
  Counts with the same points take one place when they are of the same pattern or one is a
  diagonal, triangle or combination (the best reading stays). Exception: a leading and an ending
  diagonal of the same points both stay; the pivots cannot tell them apart, they say opposite
  things, and only the parent wave can decide. `diagonal_retrace` scores only once waves 2 and
  4 are both complete.
- **A finished pattern against its "last wave in progress" reading** of the same points. A
  contracting triangle: the complete reading always replaces the other. A wave E away from
  0.7 × D scores worse once it is scored, and the thrust entry (#66) needs `e_complete`. Where
  the unfinished reading scores higher, the complete one takes that score **with its guideline
  breakdown and penalties**, in effect leaving a badly fitting wave E unscored, as it was in
  progress. Validation, soft level and penalty, parent, targets and thrust stay the complete
  count's own. A stored score is therefore always what its breakdown gives, which #29
  (calibration) recomputes and the web and the copilot show as the reason.
  Every other pattern: the complete reading wins only at an equal or higher score, so a
  finished pattern whose last wave scores badly is still stored as "in progress" (impulses and
  zigzags as on main). A finished triangle can still be missing from the stored 20 when its
  score is low and there was no unfinished reading to replace (wave E near 0.5 × D).
- **Deviation from the spec: the stored set is not the 20 best by score.** The spec stores the
  top 20 and takes the softmax over them. Below the 5 shown places, a diagonal, triangle or
  combination **in progress** (mostly weak readings of 3 or 4 pivots) is stored only when no
  other count is waiting. Size, on 30 random walks of 500 bars: 6.7 of the 20 best counts are
  missing on average (15 at most), and rank 1's relative likelihood is 7% higher on average,
  25% at most (0.062 to 0.078). The planner's 0.35 confidence filter reads this number. What
  would undo it: taking the softmax over the 20 best by score, or storing them all.
- **What the new patterns still cost v1 counts** (420 noisy impulse, zigzag and flat runs per
  noise level, main against this change): ratio noise 0.10 / path noise 0.20: top 5 270 → 266,
  stored 349 → 343. Ratio 0.15 / path 0.10: top 5 223 → 221, stored 321 → 309. Most of the
  stored loss is an impulse cut at wave 4, pushed below rank 20 by complete combinations.
- **Acceptance.** 40 runs per rig, alternating direction, the same ZigZag thresholds and noise.
  Gate: top 3 in at least 28 of 40 where the search reaches it, else a floor a little under the
  measured rate, so that a regression shows. A finished triangle is read after a 2% turn at
  finer thresholds (3% / 1% / 0.4%). The second column is a rerun on seeds not used here.

  **For the owner to accept** (top 3 of 40; gate seeds / other seeds):

  | Rig                                | Gate seeds | Other seeds | Floor | Why it is under 70%                                                                                    |
  | ---------------------------------- | ---------- | ----------- | ----- | ------------------------------------------------------------------------------------------------------ |
  | impulse cut at 5                   | 29         | 29          | 28    |                                                                                                        |
  | impulse cut at 3                   | 0          | 0           | 0     | wave 3 in progress ranks under fragments; stored in 40                                                 |
  | zigzag                             | 40         | 40          | 39    |                                                                                                        |
  | flat                               | 39         | 40          | 38    |                                                                                                        |
  | triangle at D                      | 38         | 37          | 28    |                                                                                                        |
  | triangle after E                   | 40         | 40          | 28    |                                                                                                        |
  | impulse, triangle wave 4           | 35         | 34          | 28    |                                                                                                        |
  | impulse, triangle wave 4, legs 80% | 34         | 33          | 28    |                                                                                                        |
  | impulse, triangle wave 4, legs 62% | 7          | 10          | 5     | E is often no pivot at these thresholds                                                                |
  | leading diagonal                   | 22         | 18          | 20    | zigzags of fewer pivots score higher, often by under 0.005 (see below)                                 |
  | leading diagonal 3-3-3-3-3         | 25         | 20          | 23    | the same                                                                                               |
  | ending diagonal                    | 22         | 15          | 20    | the same                                                                                               |
  | double zigzag, X 85%               | 23         | 25          | 21    |                                                                                                        |
  | double three, X 85%                | 21         | 23          | 19    |                                                                                                        |
  | double zigzag, X 50%               | 0          | 0           | 0     | the same four prices as a zigzag, which scores higher and takes the place (the points are top 3 in 39) |
  | double three, X 60%                | 0          | 0           | 0     | stored as a zigzag (below); the legs guideline also scores Y = 0.9 × W near 0                          |
  | double three, X 60%, Y 100%        | 0          | 0           | 0     | stored as a zigzag (below), with the legs guideline fully met                                          |
  | triple three                       | 0          | 0           | 0     | the legs guideline scores Y and Z = 0.8 × W near 0                                                     |

  Ranking by the exact score costs the diagonals most. With the earlier "equal to the
  hundredth" rule the three diagonal rigs were 31, 31 and 24 on the gate seeds and 22, 28 and
  24 on the others: a diagonal is capped at 0.75 and a zigzag of some of its pivots often scores
  a few thousandths more. The exact order keeps rank 1 the highest likelihood; calibrating the
  diagonal guidelines (M7) is the way to win these back.

  **A double zigzag or double three with a normal X (38.2–78.6%) is stored as a zigzag.** The
  zigzag reading of the same four points scores the same leg ratios plus one more guideline, so
  its best is 0.80 against the combination's 0.75, and the two take one place. The levels are
  the same (the invalidation price, the Y and C target ratios); only the name differs.
  Calibrating `combination_legs` alone will not change it. The double rigs that pass have X at
  85%, outside the app's own X target zone.

  Triple threes are practically never shown. `combination_legs` (0.618, 1, 1.618) is an
  assumption of ours with no source; it is left as is rather than fitted to synthetic shapes,
  for M7's calibration. What would change the rest: real data showing which ambiguous reading
  is usually right.

- **Deviations from the plan, found against #22's code.** `allowed_children` asks for the
  wave's contents with `last=False` before the parent's last wave (the plan passed `None` while in
  progress), so a triangle in a combination's Y is only a child when Y ends the count. A diagonal's
  wave 4 and a combination's second X are also clipped to P1 in the projections (the rules let
  them overlap, never pass it). A triangle's own thrust is not used for its own wave E. The soft
  level of a diagonal is wave 2 or 4 past 81%, the hard one stays the rule-bound level above.
  #21's `breakdown.ts` has the three new guideline labels. Parent and child targets are cut to
  the count's own rule window, like its own. The v2 property tests run with `derandomize`
  (the same examples in every run); one of them splits waves into finer legs and checks the
  subwave rule with its own oracle.
- **Engine version 0.3.0.** Stored beams restart.

## 2026-12-22 · First day of live data: the hole check and Bybit's internal error

- **`repair_holes` works on whole minutes.** The worker's hole check starts its window at
  `now - data.hole_check_hours`, seconds included. While less than that was stored, the window
  began at the first bar and nothing showed; with a year loaded, every minute looked missing, 72
  hours were fetched again every ten minutes and saving the "holes" broke `candle_hole`'s
  whole-minute check. The service now cuts both ends down to the minute, for every caller. The
  memory store in the tests refuses such holes too, as Postgres does.
- **One failing range no longer blocks the worker's hole check.** The other missing ranges are
  still fetched, recorded and dispatched; then the job reports the failure, and the failed range is
  asked for again ten minutes later. After three failed ranges the run gives up, as the exchange is
  probably down. A backfill step and `swellchart-data repair` still stop at the first failure.
- **Bybit's 10000, 10016 and 10429 are transient** (server timeout, "svc error", system-wide rate
  protection). ccxt reads them as permanent, so the first 10016 ended a backfill. They now count
  as `FeedUnavailable` and are retried like a timeout.

## 2026-12-22 · Multi-timeframe grid, replay and conflicts (UI·6, #24)

- **Grid on desktop only.** The 2 × 2 grid is offered at 1280 px and wider; tablets and phones keep
  one chart (a 2 × 2 at 768–1279 px is too small for four candle charts). The choice is persisted
  as `chartLayout`; a narrower window shows the single chart without forgetting it.
- **Which four timeframes.** Highest at top left, in reading order: 1w, 1d, 4h, 1h, or 1d, 4h, 1h,
  15m when the main timeframe is 15m. The main timeframe (the picker's) is marked "Main"; a cell's
  chip makes its timeframe the main one. Changing the main timeframe keeps a selected count in the
  grid (the tree spans timeframes) and still drops it on one chart (#21's rule).
- **One analysis request feeds all four.** The cells draw the counts, trees and conflicts of one
  `GET /analysis/summary` (with `focus`), not four `/scenarios` requests; candles share the single
  chart's cache. Each cell keeps its own live socket (4 in the grid): folding 15m ticks into the
  higher timeframes is a follow-up.
- **The highlighted tree.** The selected count's best tree (`focus`); with no selection, the tree
  through the main timeframe's top count. A cell whose timeframe has no count in that tree draws its
  counts without emphasis and says "Not in this tree". When the selected count is no longer stored,
  the main timeframe's top tree stands in and the header says so.
- **Synced crosshair.** A crosshair moved by the user (pointer or keyboard; Lightweight Charts marks
  these with `sourceEvent`) is followed by the other three: the bar containing the source bar's
  open, the horizontal line at the same price, cleared when that bar is off screen. Followers never
  scroll and never re-broadcast (`setCrosshairPosition` fires no event in 5.4), so there are no
  loops.
- **Conflicts are shown, not hidden** (spec: Degrees and timeframes): a banner over the grid with
  the backend's summary text and a "Show" button, a badge on each conflicting cell ("⚠ vs 1d"), a
  chip in the single chart's legend on every layout, and markers on the phone strip. Words always
  accompany the icon and the warning colour. Conflicts are #22's (adjacent timeframes only).
- **Replay cuts at bar closes.** The slider walks the closes of the last 1,000 closed bars of the
  step timeframe (the selected count's timeframe when it is on screen, else the main one), starting
  where the selected count was first stored when its detail is cached, else 100 bars back. The
  detail returns the latest 200 snapshots; past that, replay starts at the `created` event, and if
  that too is older than the latest 200 events, at the oldest snapshot returned (not the count's
  first). One time T is shown everywhere: the last point of the current step's domain at or before
  the stored time, so changing the step (another main timeframe or selection) never leaves the
  charts ahead of the label. At time T
  every chart shows only bars that closed at or before T: **a higher timeframe's bar still forming
  at T is hidden** (its stored OHLC includes later prices); building it from lower-timeframe bars
  is a follow-up. No live tail, at most 5,000 bars before T, and older pages load as needed.
- **Replay never shows the future.** Counts, trees, conflicts and the price come from
  `GET /analysis/summary?as_of=T`; a cached summary is drawn only if it was asked for a time at or
  before T (so scrubbing back never shows a later one); the forming-bar and feed rules above; gaps,
  FVGs and pivots are not drawn in replay (their stored state is current); the legend says "Replay:
  bars up to …" with the instant, or for 1d and 1w steps "bars through …" with the last bar
  included (a close instant would read as the next day, whose bar is hidden). Panels, lists and the inspector stay live; only the chart replays.
- **As-of reads need no migration.** `waves/as_of.py` takes, per scenario, the newest snapshot at or
  before T (snapshots are append-only and rank is in the fingerprint), drops counts that ended
  (terminal snapshots have no rank), that had not started, or that had left the top 20 by T, and
  keeps one count per rank (the newest snapshot holds it). Known gap: a count that left the top 20
  without its rank being taken and came back after T would show at T; with 20 ranks always filled
  when a count drops out this should not happen, and a test documents it. Replaying is equal to
  what was live at each bar (tested over a synthetic run). Analysis settings are today's.
- **The endpoint stays one.** `as_of`, `focus` and `focus_tf` are optional query parameters of
  #22's `GET /analysis/summary`; per-timeframe `as_of` is clamped to T and the price is the newest
  non-spike 1m close before T. The models live next to #22's in `api/analysis.py` and
  `web/src/lib/analysis.ts` (that endpoint's convention), not in `contract.py`. In as-of mode the
  open gaps are those the stored snapshots reference, not a live gap query (which would look ahead).
  An `as_of` more than 60 s ahead of the server's clock is a 422; within that it is read as now.
- **Caching.** The live summary: 30 s fresh, refreshed every minute and on scenario events. Replay
  summaries live under their own `replay` key (not invalidated by realtime events, history does not
  change): 5 min fresh, 2 min after last use; the next step is prefetched while playing and
  dragging is debounced 150 ms.
- **Phone swipe on the timeframe strip.** Phones get a strip of the five timeframes above the
  chart; a swipe on the strip (48 px, or a fast flick) moves to the neighbouring timeframe, taps
  and arrow keys work too. The chart surface keeps its own pan and pinch: a swipe there would fight
  them.
- **The tree in the inspector.** Ancestors (root first), the count, its children (by timeframe and
  rank, 8 at most), each with its position and next move (arrow and word), and the tree score labelled "a ranking, not a
  probability". From there: "Show on the 2 × 2 grid" (desktop) and "Replay this count".
- **Bundle.** The grid and replay load as one lazy chunk (`ChartModes`, 16.8 kB, 6.2 kB gzip; the
  inspector's tree adds 2.4 kB raw to the `ScenarioDetails` chunk). Against main, the chart chunk
  (`ChartScreen`) grows by 8.2 kB (2.8 kB gzip: the conflict chip, the mode buttons, the phone
  strip, the summary hook and the replay store) and the main chunk by 0.3 kB (0.1 kB gzip).
  `features/mtf` is in the bundle test's list of directories the main chunk must not contain.
- **Price-scale width follows the tags.** Lightweight Charts measures the price scale on a full
  update only, so tags set after the last data change (replay) were cut off. The shared tag layer
  asks for one when its tags' texts change, never on an ordinary tick. It also keeps
  measured text widths until the font string changes, so tags measured before the web font loaded
  stayed cut off: `reapplyFont` now passes a different string (one more fallback).
- **Performance** (`pnpm perf:grid`, Playwright image, software rendering, worst of three runs).
  Four charts at once, volume pane only, counts off (the counts' own cost is `perf:chart`'s): 50,000
  bars on the 1h and 4h charts, 7,000 on 1d and 1,000 on 1w (more would start before 1970).
  Panning all four together: at most 63% of frames over 25 ms, p95 50 ms (gates 80% and 75 ms).
  A user crosshair sweep followed by the other three: p95 16.8 ms (gate 50). Replay at one step per
  frame: forward p95 50 ms (gate 75), backward p95 66.7 ms (gate 150; every backward step rebuilds
  the chart's candles, see below). JS heap 169 MB with about 108,000 bars loaded (gate 400 MB). The
  plan's forward gate of 50 ms was 0.1 ms over in one of three runs, so the pan and forward gates
  are 1.5 times the worst run (75 ms), as the single-chart gate was set. `perf:chart` still passes
  (pan p95 33–50 ms, at most 75 of 139 frames over 25 ms).
- **Backward replay rebuilds.** The candle feed never removes a bar from a patch, so a step back
  rebases the chart (a full `setData`), forward steps append up to 64 bars.
- **Follow-ups.** A forming higher-timeframe bar from lower bars in replay; one socket for the grid;
  a tablet grid and a chosen set of timeframes; replaying the panels; shortcuts for grid and replay.

## 2026-12-22 · Scenario overlays and the Scenarios screen (UI·5, #21)

- **Built on #50's contract.** `Scenario` has `status`, `rank`, `current` and `left_as_of`, and
  the response types (`features/scenarios/api.ts`) mirror `api/scenarios.py`. Tests use `fakeApi`
  and seeded caches, not MSW. The picker shows "Wave counts are not available yet" only for a 501.
  `HISTORY_LIMIT` is 100 (the detail asks for `history_limit=100`;
  the backend default is 200 and the cap 1000): a count's story is read in the inspector, not
  paged, and 100 snapshots cover weeks of rescoring.
- **One focus.** The highlighted count is the selected one when it is among the current counts,
  else rank 1. Only it gets pills, an invalidation line and target bands; the other four are
  ghosted lines at 35 % with their rank digit. `[` / `]` start from the highlighted count, so `]`
  from rank 1 goes to rank 2 (`scenarioImplicit` in the UI store). A selected count below the top
  five (picked on the Scenarios screen) is drawn too, with a sixth chip.
- **Degree notation in the UI, idempotent.** Bare engine labels (1–5, A–E, W–Z) are drawn in the
  spec's degree notation; anything else passes through, so #22's backend labels need no change.
  Rules, positions and target bases are reworded the same way; screen readers get the plain
  labels ("wave 3") through a visually hidden twin.
- **Provisional is hollow; the live end is the market's.** A pivot without `confirmed_at`, or the
  end of the wave in progress, is a hollow pill. The engine's fingerprint leaves out the
  in-progress end, so the chart extends that wave to the most extreme non-spike bar since the
  stored end's bar when the market has gone further than the stored end. This is the same end the engine's
  provisional pivot has on the same series (the extreme since the stored end's bar, spikes skipped;
  measured on 540 counts it matched all of them, whereas an extreme since the wave began is wrong
  for waves that group sub-legs); the
  scan runs on every tick (every `latest.bar` change), not only on new bars, and is cheap.
- **The % distance is drawn in the pane, not in the axis tag.** Axis tags hold the price and a
  short name ("Inv", "T1"); a tag whose text changed on every tick would resize the price scale.
- **Target tags sit on the zone edge nearer the wave's start**, which the snapshot fixes, so tags
  never jump on ticks. At most three targets are drawn.
- **Likelihood bars show the share itself**, not a share of the best: 41 % fills 41 %. The caption
  is always "Relative likelihood among current counts"; bars are hidden on phones (the % stays).
- **Distances away from the chart are from the last close** (the chart's recent-candles query),
  and say so.
- **Overlays don't move the price scale.** No autoscale info from scenarios: zones and pills
  outside the visible range stay off-screen rather than squashing the candles.
- **Clicking a count on the chart selects it**; hovering shows a card (mouse only; every fact is
  also in the inspector and the screen-reader summary). Old points are placed with a new
  `timeToLogical` (exact, interpolated or extrapolated), not `timeToX`, which clamps to the first
  bar.
- **A "Scenarios" toggle, without a shortcut.** It sits with Gaps and FVGs in the rail and the
  palette and is persisted; the spec's shortcut list has no letter for it.
- **The inspector's scenario view is lazy-loaded**, because it reads the last close through the
  chart's candle module, which must stay out of the main bundle.
- **Explain stores a topic and opens the copilot drawer**; the copilot answers it in #32.
- **Colour-blind palette unchanged.** Scenario 2 and 5 share hues with the colour-blind bull and
  bear; ranks are always written and invalidation is dashed, so colour is never the only cue.
- **The picker is a radio group** (one tab stop, arrows select), so arrows typed in it no longer
  move the chart cursor (`PriceChart` ignores keys whose target is not the chart itself).
- **Owner questions, answered with the defaults** (reversible; the owner may change any of them):
  colour-blind scenario colours 2 and 5 match bull and bear; ghosted counts are plain lines with a
  rank number (no levels); the picker sits in the chart legend; inspector distances are measured
  from the last close; clicking a count selects it; the Scenarios toggle has no shortcut.
- **"Current" comes from the server, with a safety net.** A count that drops out of the top 20
  without crossing a level writes no snapshot and no event (#50), so its latest snapshot keeps the
  old rank and status. #50 therefore sends `current` on every scenario (true when absent) and
  serves a non-current one with `rank: null`. The inspector shows "Not among the current counts"
  with the reason, and hides the rank badge and "Show on chart", when `current` is false **or** the
  id is missing from `useScenarios(instrument, tf)` once that list has loaded. The earlier reading
  "null rank means it left the set" is superseded: an ended count (invalidated or superseded) is
  non-current too, and says it has ended. A completed count stays ranked and current while the
  search still finds it (#50), and when it leaves the top 20 it reads like any other departed
  count. A 404 on `GET /scenarios/{id}` only means
  an unknown id: "This count was not found".
- **History wording.** A snapshot that ends a count (invalidated or superseded) has no
  rank, so the rank change is left out next to "Status changed to Invalidated". A superseded event
  reads "Replaced" (with the rule for `wave_extended`, "Replaced (wick through the level)" for
  `wick`); leaving the top 20 writes no event, so the timeline adds "Left the top 20" at the head's
  `left_as_of` (a non-current count only). When `history_has_more`, the oldest snapshot shown
  is only a baseline: it lists no changes, since the older state is cut off.
- **Markets without wave analysis say so.** #50 runs only on `waves.instruments` (default
  BTCUSDT · Binance spot). On any other market the picker and the Scenarios screen read the list
  from the analysis settings and say "Wave counts run on BTCUSDT · Binance spot", the name being a
  link that switches to it. When the setting is unreadable (older server, not an admin), they keep
  "No wave counts on 1d yet".
- **The legend keeps off the price axis.** Its maximum width is the chart minus the real width of
  the price scale (`priceScale('right').width()`, re-read on every render and on every resize of
  the time scale: tags such as "Inv 92,506.51" widen it), not a fixed 6rem. On phones the picker is
  one row of chips; its caption is read by screen readers only and an info button explains the bars.
- **`ChartView.legendExtra` is a list of slots keyed by owner** (`{ owner, node }[]`), so #18's
  gap, FVG and pivot toggles can add a slot beside the picker instead of replacing it. The
  `test/ChartHarness.tsx` (`ChartStory`) and `test/candles.ts` exports stay as they are.
- **Ghost rank digits are drawn at full tone with a background halo**; only the ghost's line is
  faded to 35 %. The digit is the ghost's only non-colour cue and has to pass AA text contrast.
- **A complete count draws its levels from the end of its last wave**, not from wave 1. Target
  bands have no minimum bar spacing (the spec hides only FVGs on zoom-out), so they stay on screen
  when the chart is zoomed out.
- **Hover cards give the distance too**: "· −7.1% from the last close" on the invalidation and
  target cards (the target's near edge; none when the last close is inside the band). The card in
  the Scenarios list measures the target's near edge as well, as the chart's readout does.
- **The screen-reader sentence counts the stored counts** ("Wave count 7 of 8"), not the six
  drawn.
- **Rule texts are #50's, shown as they come.** #50 mirrors them for downward counts ("above"), and
  so do the fixtures. `useScenario` uses the app's retry policy (network errors and 502–504; a 404
  is not retried).
- **A replaced count links to its successor.** A `superseded` event with `by` (wave_extended or
  wick) shows "Replaced by another count", a button that selects the successor; the inspector
  fetches it, and the 404 copy covers a successor that is gone.
- **`]` from a count that left the top 20** steps from the count the chart highlights (rank 1),
  not from nothing, so it moves to rank 2.
- **Test seeds are opt-in.** `Providers` no longer seeds `scn-1`; tests and stories that open the
  inspector pass `seed={withSelectedScenario()}`.
- **Performance with overlays**: `pnpm perf:chart` runs the 50k-bar chart without any overlay
  (`FiftyThousandBarsNoOverlays`) and with five counts plus the gap, FVG and pivot layers
  (`FiftyThousandBars`) in the same run, and the layer times its own work as User Timing measures
  (`scenario:updateAllViews`, `scenario:draw`, on when `window.__scenarioPerf` is set). One run on
  the shared VPS, frames over 25 ms while panning (p95 33.4 ms in all four runs): default panes
  39 of 195 without and 54 of 178 with; all panes 66 of 160 without and 71 of 151 with. The
  scenario layer's own cost: `updateAllViews` 0.02 ms a call (28 to 34 ms in all), `draw` 0.09 to
  0.10 ms a call (27 to 37 ms in all, max 0.3 ms). The gates (80 % and 50 ms) are unchanged. The
  in-progress ends are found with a scan from the wave's start on every tick, which is not visible
  in these numbers.
- **Integration with #18 (gap overlays).** Both layers render in one fragment in `ChartScreen`.
  The gap click handler and hover card read `ChartState.hovered` when the library gives no hover
  info (touch taps), and band x positions use the shared `controller.timeToLogical`.

## 2026-12-22 · Trade planner per user and the plan API (M6·2, #25)

- **A `plans` pipeline step after `waves`.** It runs only for the BTC wave series
  (`data.wave_series_btc`): its plans target `data.plan_instrument`, the only perpetual with a
  contract spec in v1. Shared work (setup detection, basis, ATR, the parent timeframe's counts and
  #22's conflicts) is done once per bar; then, for each user who follows the wave series **or** the
  perpetual, the user's settings filter, size and store plans in one transaction. A user whose
  stored settings fail validation gets no new plans (a warning is logged), any other per-user
  failure is logged, the other users are still planned, and the step then fails so the dispatcher
  retries the bar (every write is idempotent). The expiry pass runs for every user with open plans
  on the series and timeframe, followers or not and whatever their settings: an unfollow or a
  settings value that no longer validates never strands a plan, so it still expires and leaves the
  portfolio guard. The follower query and `users_with_open_plans` are the only reads across
  users. Conflicts use only the timeframes whose wave state is at or before the bar (a retried or
  revised bar must not see newer counts of a lower timeframe).
- **No advisory lock.** A unique key per user, scenario, setup and entry kind, compare-and-set
  status updates and a row lock in the API's dismiss and journal transactions are enough: one
  dispatcher lane runs an instrument's bars one at a time. Every read finishes before the next
  connection opens; nothing reads inside a write transaction.
- **Setups** (spec: Setup types), on counts ranked in the shown five and not ended:
  - _Wave 3 after wave 2_: while wave 2 is inside 0.5–0.786 of wave 1, a limit at the 0.618
    retracement (the zone shown); once wave 3 has started and its first lower-degree wave is
    complete (wave 2 of it in progress), a stop order one tick beyond that wave's end. Stop
    beyond the start of wave 1; targets wave 3's projections.
  - _Wave 5 after wave 4_: while wave 4 is at 0.236–0.382 of wave 3 without overlapping wave 1, a
    limit at 0.382; or, in wave 5, a stop beyond lower-degree wave 1. Stop beyond the end of
    wave 1.
  - _Wave C_: B complete in its band (zigzag 0.382–0.786; flat minimum–1.05 or 1.236–1.382), a
    stop beyond lower-degree wave 1 of C ("break of the lower-degree structure"). Stop beyond B.
  - _End of correction_: a complete zigzag or flat whose C ended within a cluster width
    (max(0.5%, 0.5 × ATR)) of a C projection, and a lower-degree impulse in the other direction
    with its waves 1 and 2 under way: a stop beyond lower-degree wave 1. Stop beyond the
    correction's extreme. Gap confluence is not required (the spec says "ideally").
  - The triangle thrust and the end of a combination (wave Y or Z) came with #66 (see its
    section).
  - "Lower-degree" waves are the legs of the next finer pivot level after the wave's start (the
    level #20 checks subwaves on). An order already triggered at the bar close is not proposed.
  - The wave in progress's end is its live extreme (the stored provisional end, or a more extreme
    non-spike bar since the wave began): the stored end is stale in tracked runs.
- **Targets.** For entries inside wave 3, 5 or C, the count's own zones (#22's clusters, with
  their confluence). For limits placed in wave 2 or 4, and for the end of a correction, the next
  wave's projections from the entry (wave 3: 1, 1.618, 2.618 × wave 1; wave 5: 0.618, 1, 1.618 ×
  wave 1 and 0.382, 0.618 × (0→3); new trend: wave 3 projections of the lower-degree wave 1),
  clustered with #22's rule but without confluence. Only zones beyond the entry count; the first
  one's near edge is the first target.
- **Filters** (personal settings): relative confidence at least `min_relative_confidence` (0.35);
  net reward-to-risk to the first target at least `min_reward_to_risk` (2.0), where risk adds #7's
  per-unit cost and reward subtracts the entry fee and the exit fee plus slippage at the target;
  no current count on the parent timeframe (the next one up, as #22 nests) with relative
  confidence above `max_opposing_confidence` (0.5) whose next move opposes the plan. Such plans
  are dropped unless the new personal setting `propose_counter_trend` (default off) is on; then
  they are proposed with `counter_trend` and a warning naming the opposing count.
- **Prices.** Levels come from the wave series (spot). Each is converted to the perpetual with
  the basis = perpetual close − spot close at the newest minute both have (non-spike, within the
  last hour before the bar close). Entries and targets round to Bybit's 0.1 tick (stop entries
  outward), the stop by #7's `stop_price` (invalidation + max(0.25 × ATR(14) of the timeframe,
  0.1%), rounded outward). Plans keep both prices: the perpetual's and the spot equivalent
  (perpetual − basis), labelled approximate. Without a perpetual minute in that hour no new plan
  is made (expiry still runs). Without ATR the percent minimum applies.
- **Sizing** is #7's engine with the user's risk settings, the stored Bybit risk tiers
  (`live_perp_spec`) and the live funding rate (else the baseline, with #7's warning). Holding
  time for funding is the user's default (3 days): scenarios have no time projection yet. A user
  without account equity gets no new plans. A setup that sizing refuses (below the minimum
  order, liquidation infeasible) is skipped.
- **Warnings stored on the plan:** open gaps just beyond the plan's **stop level**
  (`waves.invalidation_gap_warning_pct`, on the stop's side, computed per setup from the gaps open
  as of the bar, not from the count's `gaps_beyond`: for the wave-3 and wave-5 stop entries the
  stop is beyond P0 or P1, not beyond the count's own hard level; shown at the perpetual price,
  and checked with `GapReader.open_gap_ids` so a gap filled since is dropped), conflicts (#22) involving the plan's timeframe, counter-trend, and
  #7's `risk_reduced` and `funding_rate_assumed`. The portfolio guard is the user's, not a
  plan's: `GET /plans` returns it, and plan events carry `portfolio_warning`.
- **Statuses.** proposed: made, entry not reached. armed: price reached the entry (a limit
  touched, or a stop order's level traded) at a bar close of the plan's timeframe, or the last
  close was already beyond a limit when it was made. taken and closed come from the journal;
  dismissed from the user. Engine changes are stamped with the bar's close, the user's with the
  request time.
- **Expiry** (proposed or armed only): the scenario was invalidated, superseded or left the
  stored set; the wave the plan trades is over (the count moved past it or completed); a limit
  placed in wave 2 or 4 whose wave ended before the entry was reached; the first target traded
  before the entry (entry and target in one bar: entry assumed first); or the bar limit, the new
  personal setting `plan_expiry_bars` (20 bars of the plan's timeframe). Changes between active,
  candidate and target_hit do not expire a plan: a limit in wave 2 enters at wave 2's own
  targets, and rank changes are noise. Taken plans never expire.
- **One plan per user, scenario, setup and entry kind**, and none while another plan for the same
  scenario and setup is open, taken, closed or dismissed: an expired limit can be followed by the
  stop-entry variant, a dismissed plan blocks the setup.
- **Portfolio guard:** the summed `risk_usd` of armed **and taken** plans (taken ones are open
  trades until the journal closes them) above `portfolio_risk_warning` (5%) of equity, using #7's
  `portfolio_guard`. M9 adds real positions.
- **Journal:** an entry is `taken`, `fill_price`, `exit_price`, `notes` (2,000 characters at
  most), perpetual prices. `taken: true` marks the plan taken (from any status but closed), an
  exit closes it; `taken: false` is a note on a plan not taken and needs notes. Refusals are 409.
- **API.** `GET /plans?status&instrument&tf&limit` returns `{plans, portfolio}`; each plan has its
  journal, both prices, sizing, warnings, management hints and the note "Analysis, not advice".
  `GET /plans/{id}` is added beyond the spec's list, for alert links and the card. Ids of another
  user's plans answer 404, as unknown ids do.
- **Events:** `plan` rows with the user's id for proposed, armed, expired, dismissed, taken and
  closed, without prices (alerts read the plan); #26 builds the alerts from them.
- **Migration** `20261222002000_trade_planner.sql` adds columns to `trade_plan` (the analysed
  instrument, timeframe, bar `as_of`, entry kind and price, `detail` jsonb, armed and
  status-change times and reason), checks (a long's stop below its entry and a short's above,
  positive reward-to-risk, armed has a time, expiry after `as_of`), the unique key and an index for
  open plans, and checks on `journal` prices and notes. No new table, so access is unchanged.
- **Small code decisions.** `PlanStore.list_plans` (not `list`: a method named `list` shadows the
  builtin in annotations inside the class). `Applied` also counts the plans armed and expired by a
  call, for the step's log line. The perpetual's contract spec and funding quote are the stored
  live values; the backtester will supply its own readers.
- **Owner questions, answered with reversible defaults:** "armed" means the entry was reached and
  the guard sums armed and taken plans; plans go to users who follow the BTC wave series or the
  Bybit perpetual; counter-trend plans are off by default; expiry after 20 bars; limit entries at
  0.618 of wave 1 and 0.382 of wave 3; only invalidated, superseded, left-the-set and traded-wave-over
  expire a plan; end-of-correction targets are the new trend's lower-degree wave 3 projections; one
  plan per scenario, setup and entry kind; no account equity, no plan.

## 2026-12-22 · Multi-timeframe nesting, target clusters, confluence and the analysis summary (M5·1, #22)

- **Inside the waves step, not a new step.** The fit-with-parent and gap-confluence guidelines
  change scores, which decide ranks and the softmax, so they run in #20's `waves` step: a hook on
  `run_search` rescores the candidate pool before duplicates are merged and the top 20 are kept.
  The beam, anchors and partial scores are unchanged, so #20's acceptance (which calls `run_search`
  without the hook) is unaffected. No new advisory lock: everything #22 writes is in #20's snapshots
  under lock 20.
- **Inputs are read before the step's locked session**, on their own pooled connection (no second
  connection under a lock): the other timeframes' current sets and `wave_state.as_of`, open gaps and
  the CME basis. Another timeframe's set is used only when its `as_of` is at or before this run's;
  gaps are those open at `as_of` (formed by then, not filled by then); FVG hiding is recomputed as of
  `as_of` by time; the basis is the newest CME minute before `as_of` (within 7 days) against spot at
  that minute, #17's rule; outside Postgres's 90 days of 1m the raw CME level is used.
- **Re-runs and lag.** A hash of those inputs (parents', children's and higher timeframes' counts by
  id, rank and complete points; eligible gaps by id and raw levels; not ATR or the basis) is kept in
  `wave_state.search.nest_fingerprint`. When it changes the timeframe re-runs at its next bar close
  ("nesting changed": no new pivots, so only finalize, rescore and reconcile). Because the dispatcher
  runs lower timeframes first, a parent's change reaches its children at their next bar: up to a day
  for 1w → 1d. A cascade, or higher-first dispatch, would remove the lag; not done here.
- **Nesting.** The parent timeframe is the next one up (15m → 1h → 4h → 1d → 1w). A child nests in
  wave i of a parent when it is exactly one degree lower (coarse in coarse, medium in medium with the
  default degrees), its pattern is one that wave allows (the catalogue's allowed positions
  intersected with the wave's structure: a motive wave takes an impulse, a corrective one a zigzag or
  flat; a flat's A takes only a zigzag), it runs in that wave's direction, starts at or after the
  wave's start bar, and stays on the wave's side of its start price (one tick of tolerance); a closed
  wave also bounds its end (bar and price). The parent's wave in progress has no far bound, because
  the stored end lags (#20 leaves it out of the fingerprint).
- **Fit with parent** = 1.0 for a child that starts at the wave's start inside a parent ranked in the
  shown five, 0.5 if only one of the two holds, 0.25 if neither, 0 when no parent admits it. It is
  absent (the score is #20's) on 1w and when the parent timeframe has no current count at the degree
  above. The parent is the best fit, then the better rank; its id is the snapshot's `parent_id`.
  `children` are not stored: they are the current counts that name the scenario as parent.
- **Gap confluence is a bonus**: 1.0 when an open CME primary gap or an open FVG is listed in one of
  the returned zones, otherwise absent (never 0).
- **Target zones.** Projections are point levels: waves 3, 5 and C as #20 had them, and corrections
  as Fibonacci retracements (wave 2: 0.382 and 0.786 at half weight, 0.5 and 0.618 full; wave 4:
  0.236 and 0.382 full, 0.5 half; zigzag B 0.382–0.786; flat B the minimum and 1.0 full, 1.236 and
  1.382 half), replacing #20's bands. The parent's projections join when the count is in its last
  wave and lies in the parent's wave in progress (same end point); the best-ranked child's when that
  child is in its last wave inside the count's wave in progress. Clusters: strongest window first,
  each spanning at most max(0.5% of price, 0.5 × ATR(14)) ("within … of each other"), so a chain of
  close levels does not grow without bound. Confluence: a CME gap's fill target or a higher-timeframe
  projection counts when it would have clustered with the zone; an FVG when its zone reaches the
  cluster (step 4's "open FVG zones"). The three strongest zones are returned, nearest first, so T1
  and target_hit keep #20's meaning.
- **Weights** (all _calibrate_, new settings): own projection 1 (corrections by preference), the
  parent's 1, a child's 0.5, CME gap 1, FVG 0.5, higher-timeframe target 0.5; strength is their sum,
  not normalised. Higher-timeframe targets are the own projections of each higher timeframe's top
  count, not its stored zones, so zones never feed on themselves; the parent is not counted twice.
- **Eligible gaps**: computed (not seed) CME session and maintenance gaps of tier primary on the
  continuous series whose spot series is the wave instrument (`spot_key_for`), basis-adjusted; FVGs
  of the wave instrument on the count's timeframe and above (1w counts use 1d FVGs). Names carry no
  price: "CME gap fill target, <CME trade date> (gap <id>)", "<tf> FVG <UTC time> (gap <id>)",
  "<tf> target <basis> (<scenario id>)".
- **Gaps beyond invalidation**: open gaps whose fill target lies beyond the hard level by at most
  `waves.invalidation_gap_warning_pct` (1%, the gap-proximity alert's distance), stored with the
  snapshot's invalidation and served as `invalidation.gaps_beyond`, for the planner's warning (#25).
- **Degree notation** follows the spec's table and #21's web notation exactly (Cycle I–V and
  lower-case a b c, Primary circled, Intermediate (1) and (A), Minor 1 and A, Minute i and a,
  Minuette (i) and (a)); a backend test pins the strings to the web module's. Stored labels,
  positions, rules and own bases stay plain (#21 notates them and needs the plain text for screen
  readers); the API adds `Wave.notation` and `position_notation` ("wave 3 of (3) in progress"), and
  foreign bases are written notated with their timeframe ("1d: (5) = 1.618 × (1)").
- **Trees** are root-to-leaf chains of current counts linked by `parent_id`; score = weighted
  geometric mean of node scores clamped to [0.01, 1], with `waves.degree_weights` (Cycle 2.0 down to
  Minuette 1.0, _calibrate_). A chain that stops early is not penalised. Plan filters still read one
  scenario's confidence on its own timeframe (spec).
- **Conflicts**: for each pair of adjacent timeframes that have counts (empty ones skipped), when the
  lower timeframe's top count is not in the best tree through the higher one's top count and the two
  imply opposite next moves (the next move of an in-progress wave is its direction, of a complete
  count the opposite of its pattern). The higher side's move is that of its tree's node on the lower
  timeframe when it has one. Computed at read time.
- **`GET /analysis/summary`**: per timeframe the shown counts with parents and children, the best
  tree and the next move; the top trees; conflicts; open gaps in target zones; the invalidation
  ladder with distances; the price. Computed per request from the stored sets (no cache; the
  copilot may cache per bar close). `/scenarios/{id}` gains `tree`. A zone gap's `kind` is a
  `GapKind` (`cme_session`, `maintenance` or `fvg`), the same vocabulary as `gaps_beyond`: the
  confluence reference stores the gap's kind and an FVG's timeframe. Rows stored before the kind
  was kept fall back to `cme_session` for a CME gap and `fvg` for an FVG. An FVG's `level` is the
  middle of its zone.
- **Gap references are checked at read time.** Zones and invalidations come from each count's last
  search, and a timeframe re-runs only at its next bar close, so a gap that filled since would still
  be listed. The summary, `/scenarios` and `/scenarios/{id}` drop gaps that are no longer open from
  `zone_gaps`, `invalidations[].gaps_beyond` and each scenario's `invalidation.gaps_beyond`, with
  one query per request (`GapReader.open_gap_ids`, public: #25's open gap beyond the stop warning
  reuses it). A zone's own price list and its names still come from the search. History entries
  keep their gaps as stored and carry no `children`: what a snapshot said then, not today's tree.
- **The rescore hook has a budget.** Confluence items are built once per context, and past the
  search deadline the hook stops (best candidates first) and the rest keep the scores the search
  gave them; the count is in the overrun log. FVGs are hidden from confluence exactly as in the gap
  module: once more than `fvg_max_age_bars` bars have closed after the candle.
- **A lower top count nested under the higher top is no conflict**, whether or not it sits in the
  higher count's best tree: the check walks `parent_id` upwards.
- **Migration** `20261222001700_wave_nesting.sql`: a check that a snapshot is never its own parent
  and a column comment. No foreign key to `scenario_head`, which already references `scenario`:
  the two would reference each other.
- **Engine version** bumped to 0.2.0: targets and scores change, so every scenario gets one
  rescored snapshot after deploy.
- **Owner questions, answered** (the first six by the orchestrator, with reversible defaults):
  (1) degree weights Cycle 2.0 … Minuette 1.0; (2) target weights (parent 1, child 0.5, CME gap 1,
  FVG 0.5, higher timeframe 0.5); (3) only primary CME gaps count, not daily-maintenance gaps or
  seed levels; (4) fit-with-parent values, and a count that fits no parent scores 0 on it;
  (5) Cycle letters are written as #21 writes them, lower case a b c (the planner's capitals were
  dropped); (6) no penalty for trees that stop early; (7) the 1% distance for gaps beyond
  invalidation.

## 2026-12-22 · Gap ledger, statistics and chart overlays for gaps, FVGs and pivots (UI·4, #18)

- **Built on #17's API.** `web/src/lib/gaps.ts` is #17's file; the only change here is the `id` field of `GapQuery` (the work began on its
  branch, before it merged); tests use `fakeApi` and seeded query caches, not MSW (as #14 and #21 do).
  A 501 from an older server shows "Not built yet" and the chart draws no gaps.
- **No mockup** (as for #14 and #21): the stories in both themes and the screenshots stand in for it.
- **Ledger.** Columns: market, kind with direction, date, CME level (the fill target), spot ≈ (the CME
  level minus the current basis, always marked approximate; BTC only), distance from each market's last
  1m close (signed; sorted by its absolute value), status (untracked gaps say so), fill % and age. It
  loads the newest 1,000 gaps matching the filters (kind, market, status, FVG timeframe, minor) and
  sorts them in the browser; more than that shows a note asking for narrower filters. Default: open CME
  gaps (open and partial), all markets, newest first. It refetches every minute while shown, so
  distances stay current. Filters and sort are kept in the browser (`swellchart-gap-ledger`) and shared
  by the screen and the drawer.
- **Minor gaps.** `display.show_minor_gaps` sets the default for the ledger and the chart; the ledger's
  switch overrides it for the ledger only, for the session: it does not change the setting and is not
  kept, so a later change in Settings reaches the ledger. FVGs (tier minor, #16)
  appear when the FVG view is chosen, whatever the switch.
- **Three versions.** Desktop and tablet: a table (the drawer's is compact and CME only, with its own market, status and minor filters: component
  state, not kept, never written to the screen's, and its Reset resets only those; the screen falls
  back to all markets when the stored one is not a market of the chosen kind). Phones: a card
  list with a "Sort by" picker. The table makes room for an open inspector instead of lying under it.
- **Statistics** use visx (the spec allows visx or ECharts; visx is a far smaller chunk; 4.0.0, the
  latest, which supports React 19), loaded only with the Statistics tab: Kaplan–Meier "still open" step
  curves on a log time axis from 1 minute, with dashed guides at 24 h, 7 d, 30 d and 90 d, one
  population at a time (market and gap type: weekend and holiday, Saturday window, daily breaks, FVGs
  per timeframe), optionally split by direction (bull and bear with a dashed second line) or size
  bucket (one hue, rising opacity). Each rate shows the gaps it rests on: filled by the horizon plus
  those followed past it (n at "to date"); the full split is in its tooltip. Untracked gaps are
  counted per group (next to the sample size) and left out, as #17 does; a group with nothing tracked
  (n = 0) stays in the table and is not drawn, and a population with no tracked gap at all shows an
  empty state that says how many are untracked.
- **Reconciliation** shows #17's report: summary, a verdict as an icon and a word, and the explanation
  and hints behind a Details disclosure. "Show gap" loads that week's gaps and selects the match.
- **Which chart shows which gaps.** A CME chart shows its own gaps at CME prices. A BTC spot or
  perpetual chart shows BTC CME gaps at the basis-adjusted level from `/gaps`, labelled "≈" (the
  current basis; approximate because it drifts). FVGs show on their own instrument and timeframe
  (not on CME charts, not on 1w). Pivots show for the chart's instrument and timeframe at one chosen
  sensitivity.
- **CME gap bands** run from the bar containing `formed_at` to the right edge while open or partial, and
  to the bar containing `filled_at` once filled, drawn at 35 % opacity. A gap that fills while watched
  fades over 600 ms (no fade with reduced motion). The penetrated part of a partial gap is lighter;
  the fill-target edge is solid. Labels: "CME 17 Dec 2018 · 3,145.00 · 62%" (CME Sat, CME daily for the
  maintenance kinds), placed by priority and dropped when they would overlap. A label that does not
  fit right of the band's start is shortened ("CME 17 Dec · 49%"); if even that does not fit it sits
  at the pane's right edge. Labels are drawn at the top, on a plate of the chart background (85 %),
  so candles never cover them.
  Label text is always drawn at the full tone (WCAG AA); only the fills and edges fade. Bands of one
  style are painted as one path, so where two overlap the colour is not doubled. A gap formed before
  the first loaded bar starts at an extrapolated x, not at the first bar. Untracked gaps are not
  drawn. Zoomed out below an FVG's 3 px a bar, only the selected band is still drawn (its zone and
  outline match the autoscale). The ledger lists untracked gaps; "Show on chart" is off for them,
  saying why.
- **FVG zones** are quieter (`gap-fvg`, lighter fill), only open or partial ones, start at the middle
  candle, hide below 3 px a bar and drop their labels below 8 px.
- **Pivots** are a thin neutral zigzag with H and L letters; the provisional extreme is hollow and
  dashed. Off by default (calm by default; #21's wave labels sit on the same pivots); the choice (off,
  coarse, medium, fine) is saved in the browser and sits under Overlays and in the palette. No letter
  shortcut (the spec lists only G and F).
- **Tag and readout.** The nearest open CME gap gets the price tag (priority 30, as the overlay README
  says) and fills the readout's "Gap" distance; FVGs do neither. The tag is recomputed only when the
  nearest gap changes, not on every tick.
- **Selecting a gap** (ledger, chart click, palette, tray) shows it in the inspector, side panel or
  phone sheet. When the chart is mounted and draws that gap, the chart scrolls so the gap's formation
  sits a quarter from the left (unless it is already in view) and the price scale includes the gap:
  only the selected gap feeds autoscale, and autoscale is switched back on. A gap older than the
  loaded bars scrolls to the oldest bar, which loads one older page at a time and tries again, until
  the gap is in view or no page can bring it in (no older bars, or the 50,000-bar cap): then the view
  goes back to where it was and a status line says "This gap formed before the loaded history."
  "Show on chart" turns on the layer the gap needs (G or F), switches to an instrument that shows the
  gap (and the FVG's timeframe), opens the chart and selects it; on a phone it closes the sheet. A CME
  gap that formed beyond 50,000 bars of the current timeframe moves the chart to 1d (1w if 1d cannot
  reach it) and a status line says so. The chart draws the selected gap even when its own query did
  not return it (a minor gap with the setting off, a filled FVG, one beyond the newest 2,000), taking
  it from the cache or a lookup by id.
- **Lookup by id.** `GET /gaps` takes a repeatable `id` (at most 100; the only backend change), so
  the inspector can find any gap, whatever its age, that a `gap` event refers to. It looks in any
  cached gap list first; selecting a row also stores it under `['gaps', 'one', id]`; otherwise it
  asks `/gaps?id=X&hidden=all&source=all`.
- **Taps on bands.** The click handler reads `param.hoveredInfo`/`hoveredObjectId` and falls back
  to `ChartState.hovered` (#21) for touch taps that arrive without hover info; the hover card reads
  `hovered` too, so it has no crosshair subscription of its own. The bands' x positions use the
  chart's shared `controller.timeToLogical` (exact, interpolated or extrapolated).
- **Limits of the chart overlays:** the CME list is the newest 2,000 gaps of the market (`has_more` is
  ignored; with minor gaps on, older primary gaps can drop off); pivots are the latest 1,000 (on 15m
  that covers far less than 50,000 bars); the palette's "Open gaps" are the nearest 8 of the newest
  200 open primary gaps, untracked included. The selected gap is always added.
- **Live updates:** `gap` events already refresh every `['gaps']` query (250 ms batches). FVGs and
  pivots have no events: the chart refetches them 45 s after its newest bar changes (the worker's
  steps run after the bar closes), with a 10-minute safety net.
- **Shortcuts are ignored inside list boxes, menus and combo boxes** (Radix Select's typeahead), besides
  text fields: G on a focused Market select picks "GC" without toggling gaps.
- **Bundle:** the ledger, the gap inspector and the statistics are lazy (`app/shell/lazyViews.tsx`);
  `bundle.test.ts` also keeps the gap and pivot chart code and visx out of the main bundle. Main bundle
  283.78 → 287.48 kB gzipped (the palette's gap list, the pivot picker, the shortcut guard); lazy
  chunks: ledger 4.54 kB, inspector 2.22 kB, statistics 26.88 kB.
- **Performance with overlays** (`perf:chart`, 300 CME gaps, 200 FVGs, 1,000 pivots on 55,000 15m bars;
  Playwright Docker image). The gate (share of pan frames over 25 ms at most 80 %, p95 at most 50 ms)
  passed in every run. What the overlays cost was measured in one run with the same story with and
  without them, interleaved over three rounds (`CHART_PERF_COMPARE=1`, test "overlay cost, on and
  off"): a first version (every `updateAllViews` call recomputed 500 bands; Lightweight Charts calls it
  about 18 times a frame) cost 17 points of frames over 25 ms on the default panes (52 % against
  35 %). After culling bands outside the visible prices, one path and one fill per style, precomputed
  colour strings, cheaper label placement, batched pivot strokes and computing the views only when
  the range, size, scale or bands change: default panes 29 % with overlays against 29 % without
  (rounds 25/34/27 against 27/23/38), all panes 49 % against 39 % (44/57/45 against 36/33/47); p95
  33.4 ms in all twelve runs, none reaching 50 ms. The machine is shared, so a single round varies by
  10 points either way; the means are what to read. A re-run after the label plate and the zoom-keeping
  reveal (same machine, busier): default panes 40/41/65 % with overlays against 35/33/33 % without, all
  panes 66/62/59 % against 64/79/51 %; p95 33.4 ms except 50 ms in one default round; the gate passed.
  The default-pane difference is inside the machine's noise (one round at 65 %), not a measured cost.
- **Not built:** gap alerts and proximity alerts (#26); the 2×2 grid (#24); confluence (M5); copilot gap
  tools (M8); `1d_session` bars on `/candles` (CME daily charts use UTC daily bars, on which a weekend
  gap still shows between Friday's and Sunday's bars).
- **Owner questions, answered with reversible defaults:**
  1. BTC CME gaps on the BTC spot and perpetual charts at the basis-adjusted level (alternative: only
     on the CME chart).
  2. Filled CME gaps stay on the chart, faded, between formation and fill (alternative: hide them).
  3. Pivots off by default.
  4. Selecting a far gap rescales the price axis to include it.
  5. The ledger's minor switch does not change the saved setting.
  6. Survival curves on a log time axis.
  7. CME daily charts on UTC bars, not CME session bars (`1d_session`).

## 2026-12-22 · Wave search, snapshots and lifecycle (M4·2, #20)

- **Two proposal levels per timeframe.** The coarse pivots propose counts at the timeframe's higher
  degree (subwaves checked on the medium pivots), the medium pivots at its lower degree (subwaves on
  the fine pivots); the fine level only checks subwaves (spec: Sensitivity levels). Both feed one
  ranked set per timeframe: the top 20 after merging, softmax over those 20.
- **Anchors.** Only suffix extremes can start a count that is still valid now (a low with nothing
  lower after it, a high with nothing higher). They are ranked by the log ratio to the farthest
  price after them ("largest swings"); the window's high and low are among them. At most 8 per
  timeframe across both levels, from confirmed pivots only (so they change only when a pivot is
  confirmed, not on every bar). An expanded flat whose B undercuts its start is found only while its
  start is still a suffix extreme (revisit with #23).
- **The walk.** Pivots are fed in time order to a beam of partial counts (impulse, zigzag, flat from
  every anchor). A pivot in the wave's direction extends the wave or is an inner pivot; a pivot
  against it is either an inner retrace (only while it stays on its side of the wave's start, equal
  allowed) or ends the wave and starts the next. Hard rules run after every new label (#19's
  `validate`, first failure). The beam keeps the 200 best by #19's score without bars. At `as_of`
  the provisional extreme is applied once more, so the last wave is read both as in progress and,
  for the pattern's last wave, as complete; complete counts live only during the first leg after
  them. A count with no closed wave (wave 1 or A in progress) is not emitted.
- **Incremental search.** New confirmed pivots extend the stored beam. The search restarts from the
  anchors when the anchor set changes, the pivots it was built from changed (a revision; detected by
  a hash), the settings hash or engine version changed, or at the first run of a UTC day.
- **Budget.** 15 s (5 s until #73) per instrument and timeframe for the whole search, as a hard limit. Past half of
  it the beam narrows to 20 for the rest of the walk; past the whole budget it narrows to the shown
  5 and finalization reads only the first entries (best first, at least 5 per level), so the walk
  still reaches `as_of` and the search ends close to the budget. Merging and ranking count against
  it; an overrun is logged as a warning and `wave_state.timed_out` is set.
- **Duplicates** are counts with the same pattern, direction and number of points whose points lie
  within one bar and one tick; the higher score stays (then in progress over complete, then coarse).
- **Statuses.** active = rank 1–5 of the stored 20 (shown), candidate = ranks 6–20, target_hit = the
  wave in progress reached its first target zone, completed = every wave closed (it stays in the set
  while the search finds it and price has not gone past its end), invalidated and superseded are
  final. Leaving the top 20 is not final: the scenario gets `current = false`, keeps its status and
  gets no snapshot or event, and a count with the same points that returns within 100 bars of
  leaving (`scenario_head.left_as_of`) keeps its id. The API marks such a scenario `current: false`
  with `rank: null`; `GET /scenarios?status=` with a non-terminal status lists only scenarios in the
  stored set, while `invalidated` and `superseded` list ended ones. `ScenarioOut.current` is false
  for
  a departed and for an ended scenario, and `left_as_of` (head's row only) says when a departed one
  left. History rows keep what they were when written: in the set, with their rank then.
  A departed count is followed only while it is inside the 100-bar return window: its level is
  checked against the bars then, and if crossed it ends (invalidated, or superseded for a wick)
  like any other scenario. Crossing a departed count's level does not by itself start a search; the
  next search, for whatever reason, ends it. After the window it is frozen for good:
  `current = false`, its last status kept, no rank, never ended (a stored set of 20 per timeframe
  and a few counts per bar leaving make these rows accumulate; they are cheap to keep, and a
  maintenance job may archive them later). A complete count whose end price has passed (a bar
  beyond it since) is not offered by the search and is superseded (wave extended).
  Rank changes are `rescored` events (there is no separate "activated" event type).
- **Invalidation by position** follows the spec's table; added rows: flat in wave C (beyond the end
  of B) and complete counts (beyond their last point, superseded). Levels from #19's strict rules
  (P2 > P0, P4 > P1, zigzag B < 100%) are crossed on a touch; the start of the wave in progress and
  flat B's 138.2% only when passed. In waves 3 and 5 crossing supersedes the count (wave 2 or 4
  still
  extending) unless P0 (or P1) is crossed too, which invalidates it; the successor found on the same
  run is linked (`by`, `supersedes`).
- **The trigger** (`waves.invalidation_trigger`) decides when price crosses a level: the low or high
  (trade through) or the close (close beyond). Counts themselves are built from pivots, which are
  bar extremes, so with close beyond a wick can still make the next search recount: the scenario is
  then superseded rather than invalidated: the event reason is `wick`, for a count whose level only
  a wick crossed (the search no longer finds it, so it can never come back).
- **Soft invalidation** (always on a close): wave 2 beyond 0.786 of wave 1, wave 3 back below the
  end
  of wave 1, wave 4 beyond 0.5 of wave 3, wave 5 back below the end of wave 3, zigzag B beyond 0.786
  of A, zigzag C back inside A, flat B beyond 1.236 of A. Crossing subtracts
  `waves.soft_invalidation_penalty` (0.15, new, _calibrate_); momentum is not used yet.
- **Targets on one timeframe** (until #22 clusters them): wave 3 at 1.0, 1.618, 2.618 × wave 1 from
  the end of wave 2; wave 5 at 0.618, 1.0, 1.618 × wave 1 and 0.382, 0.618 × (start of 1 to end of 3)
  from the end of wave 4; C at 0.618, 1.0, 1.618 × A from the end of B; corrective waves as bands
  that
  match the planner's setups and #19's bands (wave 2: 0.5–0.786, wave 4: 0.236–0.382, zigzag B:
  0.382–0.786, flat B: minimum–1.05 and 1.236–1.382). The three nearest from the wave's start are
  returned, strength 1 each.
- **When something is written.** On each closed bar the step checks the stored counts against the
  new bars (invalidation, targets, soft levels). It searches again only when a pivot is confirmed at
  any level or one of those checks fires. A snapshot is written only when its content changed; the
  end of the wave in progress moving is not a change (the chart draws it from `/pivots`).
- **Order and repeats** (#9's dispatcher): a repeated `as_of` with the same inputs writes nothing;
  an
  older `as_of` (a revision) is skipped, and the newest `as_of` that the dispatcher runs again
  afterwards restarts the search. At that same `as_of` the existing snapshots are replaced: the one
  exception to append-only, limited to the newest `as_of` and to revised data.
- **Storage.** `scenario_head` (one row per scenario: latest snapshot, status, rank, whether it is
  in
  the current set, the content fingerprint) and `wave_state` (the beam, anchors, frontier, hashes)
  are new (migration `20261222001500`); `scenario.rank` is added. Snapshot details the contract does
  not carry (points with confirmation times, sensitivity, scale, pending rules, soft level, targets
  reached) are in `labels` and `invalidation` jsonb. Ids are `<instrument slug>-<tf>-<number>`
  (`btcusdt-binance-spot-1d-000123`). Writes hold advisory lock (20, instrument × timeframe).
- **Events.** Every state change is a `scenario_event` row. Realtime `event` rows (type `scenario`)
  go out once per invalidation, wave-extended supersession, target hit and completion, plus one
  summary per run that wrote snapshots, so a re-ranking of 20 counts is one tray line.
- **Only `waves.instruments` are analysed** (new setting, default the BTC wave series,
  `BTCUSDT@binance-spot`), to keep the worker's CPU for the wave series. Spec: wave-analysis series.
- **Contract.** `ScenarioOut` gains optional `status` and `rank` (also in
  `web/src/lib/contract.ts`).
  `score_breakdown` holds the guideline scores, `penalty_<name>` and `soft_invalidation` as negative
  amounts. Labels are plain (1–5, A–C) and the position reads "wave 3 in progress, subwave 3 of 5"
  until #22 adds degree notation and nesting; `parent_id` and `children` stay empty until then.
- **API.** `GET /scenarios?instrument&tf&status&limit`: without `status` the current stored set by
  timeframe and rank; with it the latest snapshots of scenarios in those statuses, newest first.
  `GET /scenarios/{id}?history_limit`: the latest snapshot, its history oldest first and its events.
- **Deviations while building.** The chart extends the wave in progress from the candles: the
  non-spike extreme since the stored end's bar (inclusive), which equals the engine's provisional
  end on the same series (540 of 540 on the test rig). It is not the extreme since the wave began:
  a wave that groups finer legs can have an earlier sub-leg extreme. That is why the fingerprint
  leaves the end out. Soft levels with `after_exceeding` (wave 3 back below the end of
  wave 1, wave 5 back below the end of wave 3, zigzag C back inside A) hold only while price has
  exceeded the level and the latest close is back past it, so a count that wiggled back and then
  continued is not penalised for good. `event` rows carry `type`, `ref_id` and `payload` only: the
  core table has a `user_id`, left null because scenario events are shared by all members. The
  successor link searches all candidates of the run. The "tracked" path (nothing new) updates only
  `wave_state.as_of` and `updated_at`, not the stored search.
- **Calibration changes made with the acceptance test (#19's values, set here).**
  `SUBDIVISION_EXTRA_LEGS_SCORE` is 1.0 (was 0.75): finer legs that group into the right structure
  are a match, and every true impulse has them because its legs are checked two degrees down, so
  0.75 put each true impulse below its lower-degree competitors. `waves.score_prior_weight` is 2.0
  (was 1.0, _calibrate_): with 1 a three-point zigzag reading with two perfect guidelines scores
  0.833 and outranks a true impulse with a mixed score; a flat or zigzag with all guidelines at 1
  now scores (3 + 2 × 0.5) / 5 = 0.8. Both are first values; the backtester recalibrates them.
  The synthetic generator now keeps interior bars strictly inside each leg's range, so a labelled
  point is the unique extreme of its legs: before, clamped bars printed exactly the end value two
  or three bars before it, and the ZigZag, which keeps the first of equal extremes, put the pivot
  early.
- **Acceptance.** The synthetic acceptance test (36 fixed runs: 12 impulses, 12 zigzags, 12 flats;
  ZigZag 5% / 3% / 1%) passes a run when the true count is one of the first 3 of the pooled ranked
  list, as the spec stores it (coarse and medium proposals together), and requires 70% and the true
  pivots among a proposing level's pivots in every run. Result: 30 of 36, and on 60 fresh seeds
  (20 per pattern) 47 of 60. By pattern and cut: impulses cut at wave 5 pass 6 of 6 (fresh 7 of
  10), impulses cut at wave 3 pass 0 of 6 (fresh 0 of 10), zigzags 12 of 12 (20 of 20), flats 12 of
  12 (20 of 20). Earlier versions measured within a sensitivity, which weakened the measure and
  changed nothing; the impulses ranked low because of the scores above, not because the search
  missed the count (it stores the true count in every run where the true pivots exist). Of the 8
  runs once reported as missing pivots, 6 were upward zigzags whose B leg (4.5%) is under the 5%
  coarse threshold (the medium level proposes them) and 2 were the generator artefact above.
- **Accepted: an impulse with wave 3 in progress ranks behind the zigzag readings of its points.**
  The true count never ties with them. Wave 2 is scored by its preferred points, which gives a
  little under 1, while zigzag B is scored as a band at exactly 1.0 (the spec's scoring), so the
  zigzag readings of the same points score 0.75 and the true impulse 0.7497. Measured on the
  runs cut at wave 3 (6 fixed, 10 fresh): 0 of 16 reach the top 3; the true count ranks 5 to 9,
  behind up to four band-scoring zigzags of the medium pivots, and is outside the shown five in
  half the runs; the zigzag twin ranks 1 or 2 in all of them. The count is stored and shown in
  the full list, so nothing is lost, but the screen's top five is not the impulse. The scoring
  stays as the spec has it; the owner decides (question 5).
- **Owner questions** (the defaults above stand until answered):
  1. Is "active = ranks 1 to 5, candidate = ranks 6 to 20" the right meaning of the two statuses?
  2. With close-beyond as the trigger, a wick can still cause a recount that supersedes (not
     invalidates) the scenario. Is that wanted, or should a wick never end a count?
  3. Wave counts only for the BTC series on Binance spot (`waves.instruments`). Which other
     instruments, and when?
  4. The soft-invalidation levels and the 0.15 penalty are first values to calibrate. Any levels you
     want changed first?
  5. Should a zigzag's wave B be scored like an impulse's wave 2 (preferred points plus a
     half-weight band)? Today, with wave 3 of an impulse in progress, the true impulse ranks 5 to 9
     behind up to four zigzag readings of the same points (0 of 16 synthetic runs in the top 3,
     half outside the shown five), because the band scores exactly 1.0.

## 2026-12-22 · Gap statistics, seed reconciliation and the gap API (M2·3, #17)

- **Kaplan–Meier time to fill** (spec: Fill statistics; domain fact 5). One observation per tracked
  computed gap: time from `formed_at` to `filled_at` for a filled gap; for an open or partial gap,
  censored at its instrument's fill watermark (`gap_fill_watermark.tracked_until`, capped at now; now
  when the instrument has none). Calendar time, floored to whole seconds, never negative; a
  first-minute fill is 0. S(t) = Π over distinct times t_j ≤ t of (1 − d_j / n_j), where n_j counts
  every gap with time ≥ t_j: a gap censored at the same time as fills is still at risk then.
  Fill rate at h = 1 − S(h), reported only when some gap was followed at least h or the curve has
  reached 0; otherwise null. Each rate carries its sample sizes: filled by h, censored by h, followed
  beyond h (they add up to n). "To date" is 1 − S at the longest observation. The median is the
  first time S ≤ 0.5.
- **Which gaps count.** Computed gaps with a fill state for their current identity (a `gap_fill`
  row matching the gap, as #16's tracker checks). Gaps not tracked yet (formed before the 90 days of
  1m in Postgres and `gaps fills` not run, or just revised by #15) are left out and counted as
  `untracked`. Minor gaps and hidden FVGs count (#16 default 5); seed rows never do.
- **Splits.** Any of instrument (the spec's market), kind, tier, FVG timeframe, direction and size
  bucket; default instrument, kind, tier, timeframe, because `maintenance` mixes the primary Saturday
  window with minor daily breaks and FVG timeframes fill at very different speeds. Filters for each,
  and a formation-date range; no status filter, which would bias the estimate.
- **Size buckets:** new shared setting `gaps.size_buckets_pct`, default 0.1, 0.25, 0.5, 1, 2, 5% (7
  buckets). Size = zone height ÷ fill target (for a session gap |after − before| ÷ before, #15's
  size). A size equal to a boundary (within 1e-9 relative) goes to the bucket above. Assigned at query
  time, so a change applies at once.
- **Performance.** One read-only projection query computes every duration in SQL; Kaplan–Meier runs
  in Python per group. Each `/gaps/stats` response is cached in the API process per query for 60 s
  and per data version (every watermark's `updated_at`, the computed-gap count and the newest gap
  id: a fill run on any instrument, an insert or a deletion moves it). A gap revised in place
  (`gaps history`, `gaps fvg`) leaves the version as it is; the 60 s limit bounds how stale a
  response gets then.
- **Seed rows** (`swellchart-data gaps seed`, idempotent: inserts, updates and deletes so the stored
  rows equal `gaps/seed.py`). Instrument `BTC@cme-continuous`, kind `cme_session`, tier primary,
  `formed_at` the list's Monday at 00:00 UTC, `fill_target` the level, no direction, zone, contract
  or break; status as on the list (filled seeds: `fill_pct` 1, no `filled_at`); the note says
  "marked no longer valid". A partial unique index (instrument, `formed_at`) for seeds and a check
  that a seed is never an FVG or tied to a break (migration `20261222001200_gap_seed.sql`).
  Run `gaps seed` once per environment; the reconciliation report does not need it.
- **Reconciliation.** The report reads the list from code and the computed BTC session gaps (not
  FVGs) from the database. Same week = from the Saturday before the list's Monday to the Saturday
  after, 00:00 Chicago time (the Sunday 17:00 CT reopen belongs to Monday's trade date), by
  `formed_at`. The match is the nearest fill target within `gaps.seed_match_tolerance_pct` (0.5%,
  inclusive), weekend, holiday and daily-break gaps alike; ties go to primary, then earlier. List
  "open" agrees with computed open or partial, "filled" with filled; status as of the BTC fill
  watermark, not as of the list's date; an untracked match gets no verdict. Unmatched levels get a
  reason (`no_history`, `no_break`, `no_gap`, `outside_tolerance`) and hints: a weekend break below
  the minimum gap size and how far its prior close is, a break without a price and its note, the
  other edge of a gap matching instead, and a match one week off.
- **`GET /gaps`.** Newest first, `limit` 200 (max 2,000) and `offset`; filters for instrument, kind,
  status, tier, FVG timeframe, hidden (`visible` by default, `hidden`, `all`), source (`computed` by
  default, `seed`, `all`) and a formation range. Each gap carries its CME level (`fill_target`),
  size and bucket, age, time to fill, whether its fill state is tracked, and its distance from the
  instrument's newest non-spike 1m close, (level − price) ÷ price. BTC CME gaps also carry a spot
  equivalent, level − current basis, flagged `approximate`. The current basis is the newest CME 1m
  close minus spot at that bar's close, by #15's rule (spot = `data.wave_series_btc`). Other markets
  have no spot series, and FVGs are already on spot or perpetual prices: no equivalent.
- **`*_pct` fields are fractions** in the API, as in the settings.
- **Web types** are in `web/src/lib/gaps.ts` (with path builders and fetchers), next to `market.ts`
  and `sizing.ts`; `contract.ts` stays the scenario contract.
- **The fill watermark** (`tracked_until`) moves even while the fill tracker skips gaps it cannot
  cover, so an open gap is censored at it only when it has a `gap_fill` row for its current
  version; every other gap is `untracked` (see "Which gaps count").
  The watermark is approximate by up to one run for a gap whose live write the fill tracker's
  compare-and-set skipped: it still advances, and the next run corrects the gap (that holds for a
  gap that is still open, not for one a backfill found filled; next entry).
- **A backfill behind the watermark still writes the row of a gap it found filled** (a change to
  #16's `PostgresFillStore.save`, found in review). Such a gap's checkpoint is final and no live run
  revisits it, so its `gap` row would have stayed `open` for good while the statistics counted it
  as open and tracked. Non-final checkpoints keep the checkpoint-only rule, and these row writes
  raise no events. As a safeguard the read side also treats a gap with a final checkpoint but a
  row that is not `filled` as untracked.
- **Survival curve:** fill times only (one point per distinct fill time), thinned to about 300
  points with the last one kept; rates and the median always use the full curve. Clients prepend
  (0, 1).
- **`untracked` is counted per group** as well as in total, so a row's sample-size caveat says how
  many of its own gaps are missing; a group with only untracked gaps is listed with `n = 0`.
- **Not built:** the ledger screen, stats tab, survival-curve chart and overlays (#18); gap alerts
  (#26), which must skip seed rows; confluence with wave targets (M5).
- **Owner questions, answered with reversible defaults:**
  1. Size bucket boundaries: 0.1, 0.25, 0.5, 1, 2, 5% (a setting).
  2. When did the contact send the list? Today a seed "open" level that filled after the list was
     made shows as a disagreement (with its fill date in the explanation); with the date, such
     levels could count as agreeing.
  3. May a seed level match a daily-break (minor) gap? Default yes, nearest wins, with a hint.
  4. The list's convention (spec open question): matched on the fill target (prior close); a level
     that matches the other edge is reported as a hint, not a match.

## 2026-12-22 · Swing confirmation times can tie (#12 follow-up)

- **`confirmed_at` is non-decreasing along a level's pivots, not strictly increasing.** A
  confirmation is stamped with the end of the confirming bar's bucket. A futures roll week is one
  bucket with two bars (two contract segments). The first segment can confirm one pivot and the
  second the next, so both carry the bucket's end. The property test asserted `<` and failed on
  such cases (about one CI run in six, as Hypothesis found a roll bucket). The test now asserts
  `<=` and stays strict when every bar has its own bucket; the shrunk case is pinned as an example.
- **Ties are safe downstream.** Nothing orders by `confirmed_at`: pivots are keyed and ordered by
  `ts` (unique per level). The as-of filters `confirmed_at <= T` and `> T` treat both pivots of a
  tie alike, as no checkpoint is taken inside a bucket and a resume deletes by the checkpoint's
  bucket end. A result as of the bucket's close has both, and one as of an earlier time has neither.

## 2026-12-22 · Gap fill tracking and fair value gaps (M2·2, #16)

- **One fill tracker for every computed gap** (session gaps and FVGs; seed rows are not tracked). It
  reads the instrument's own 1m bars (the unadjusted continuous series for CME), oldest first, with
  spike bars dropped. MBT fill-in minutes are bars of the continuous series and count for fills: the
  spec bars MBT only as a source of gaps.
- **Scan start.** Session gaps from `session_break.first_bar_at` (`formed_at` − 1 minute), so a gap
  filled in its first minute is found; FVGs from `formed_at`, the close of the third candle.
- **"Inside one contract."** The tracker keeps the range traded by the current contract segment (a run
  of one `contract_symbol`). The gap's own segment starts at its near edge (the first price after the
  break). A gap fills at the first bar after which that range reaches the target: in the gap's own
  contract that is the spec's rule (an up gap fills when a low trades at or below the target, a down
  gap when a high trades at or above it), including a later break inside the contract that jumps
  across the target. A roll starts a new segment at the new contract's first bar, so a roll jump across
  the target is not a fill; the gap fills once the new contract itself trades at the target. A new
  contract whose first trade is exactly the target fills it. A roll back to an earlier contract is a
  new segment too.
- **Fill state.** `fill_pct` = deepest penetration from the near edge ÷ zone height, counted only in
  segments still on the gap's side of the target; 1 when filled (a value that rounds to 1 but is not
  filled is stored just below 1). Status open (no penetration), partial, filled; it moves back if
  revised 1m bars undo a fill. `filled_at` is the close of the filling 1m bar (so a first-minute fill
  has `filled_at` = `formed_at`). `max_excursion` is in price units: the furthest price travelled away
  from the near edge before the filling bar (of that bar only its open counts, since the 1m order
  inside it is unknown), on the raw series, roll jumps included; it is kept up to date while the gap is
  open.
- **Incremental runs rescan the last 7 days from a daily checkpoint.** `gap_fill` holds each gap's state
  at UTC midnight at or before the run's end minus 7 days, plus a copy of the gap's zone, target,
  direction, contract and formation time. A run resumes there, so revised 1m bars of the last 7 days
  are seen; older revisions come with backfills, after which `swellchart-data gaps fills` is run (as for
  #15's `gaps history`). A gap whose identity changed (#15 revised it) is tracked again from the start;
  a deleted gap takes its state with it. A gap that filled before its checkpoint is final and no longer
  loaded; the `checkpoint_at` of such a row says when it became final in a live run and the backfill's
  checkpoint in a backfill, everything else in it is the same. Live runs read Postgres only: a gap
  whose start is older than the 1m bars there is left to `gaps fills`, and the worker logs how many.
- **Backfills and the worker.** `gaps fills` without the archive reads Postgres's 1m bars only, so it
  leaves gaps that start before them alone (reported as needing the archive), as the live tracker
  does. A backfill is safe alongside the worker: its save, under the instrument's lock, writes only
  checkpoints when a live run already moved the watermark past its end (plus the row of a gap it
  found filled, which no live run would revisit; #17), and a live write is a
  compare-and-set on the checkpoint it read, so the later writer never undoes the other's state or
  repeats an event. The live run announces fills of gaps formed within 7 days before the watermark
  (the window #15 announces `formed` and `revised` in), also for gaps #15 just revised; a deploy
  (no watermark) and a backfill (which ends 7 days before the data) announce nothing.
- **When it runs.** Session gaps after every CME poll that stored minutes, right after #15's detector;
  FVGs in the pipeline step `fvgs` (between `data` and `swings`) on each bar close of an FVG timeframe,
  for every FVG of the instrument. `gap_fill_watermark.tracked_until` records the 1m data each
  instrument's fill state is as of; a run that ends earlier (a revision dispatch as of an older bar) is
  skipped, as the dispatcher re-runs the newest bar next. #17's statistics may count an open gap as not
  filled up to the watermark only if the gap has a valid `gap_fill` row: the watermark also advances
  while gaps older than Postgres's 1m bars are skipped (`needs_history`), and those were not tracked. A failing fill run in the `fvgs` step is logged and does not stop the swing step
  behind it; the next bar close retries.
- **Events.** `gap` events with `action` partial, filled or reopened, for primary session gaps only (as
  #15 does for formed, revised and removed); none for minor gaps or FVGs, which the chart refetches on
  bar close, as it does pivots. No event when a gap is tracked for the first time unless it formed after
  the previous run, so deploying this or running a backfill sends no burst of old fills. `gaps fills`
  writes no events.
- **Locks.** Advisory namespace 16 (instrument id) is new: FVG writes and fill writes. Fill writes take
  15 (#15's session-gap lock) first, then 16, and skip a gap whose identity changed since it was read.
- **FVG rules.** Bullish at candle i: high(i−2) < low(i), zone [high(i−2), low(i)], fill target
  high(i−2). Bearish: low(i−2) > high(i), zone [high(i), low(i−2)], fill target low(i−2). Strict
  inequalities. The three candles are adjacent stored bars, none a spike, all of one contract. Height ≥
  `gaps.min_fvg_atr_multiple` × ATR(14) at candle i (TradingView's ATR over the non-spike bars; within
  1e-9 of the minimum counts); no FVG before the ATR exists. `formed_at` is candle i's close.
  `tier` is minor; `tf` is set (a new check: only FVGs have one); one FVG per candle (unique index).
- **FVG instruments: `data.wave_series_btc` and `data.plan_instrument`** (no new setting). Only the
  instrument's own bars: for a series with an older spliced history (Bitstamp before the Binance
  daily bars) the step reads the instrument's own bars instead of the spliced frame, so no Bitstamp
  bar feeds an FVG or its ATR, not even at the overlap.
- **Live scope.** Each step run re-detects the FVGs whose candle closed in the last 7 days, with the ATR
  of the data step's window (5,000 bars); `swellchart-data gaps fvg` detects the whole history with the
  ATR from the first bar. The two ATRs agree to float rounding.
- **Hiding.** An FVG is hidden once more than `gaps.fvg_max_age_bars[tf]` bars of its series closed
  after its third candle, counted in stored bars. It is recomputed both ways on each newest run, so a
  raised limit shows FVGs again; a timeframe missing from the setting hides nothing, and a limit at or
  above the analysis lookback hides nothing. Hidden FVGs are still tracked.
- **Commands.** `swellchart-data gaps fvg` (FVG history) and `gaps fills` (fill state from formation,
  month by month through the 1m archive). Both write no events.
- **Not built:** statistics, seed reconciliation and the gap API (#17), the ledger and overlays (#18),
  alerts (#26), confluence with wave targets (M5).
- **Owner questions, answered with reversible defaults:**
  1. MBT fill-in minutes count for fills (they are BTC1!-missing minutes; TradingView's BTC1! has no
     MBT prints).
  2. After a roll jumps across the target, the gap fills when the new contract trades at the target
     (alternatives: never, or treat it as filled).
  3. FVGs are tier `minor`, so the ledger's default (minor hidden) hides them until shown.
  4. `max_excursion` is in price units on the raw continuous series, roll jumps included.
  5. Hidden FVGs keep being tracked, so their fills still count in statistics.

## 2026-12-22 · Wave rules and scoring (M4·1, #19)

- **Pure functions, nothing stored.** `swellchart.waves` judges one labelled count over pivots:
  hard rules, subwave check, guideline scores, score. No table, pipeline step or endpoint: the
  search, snapshots, lifecycle and API are #20's, the parent-fit and gap-confluence guidelines
  #22's, diagonals, triangles and combinations #23's.
- **Pivots by shape, not by import.** The engine reads any object with `ts`, `price`, `kind` and
  `confirmed_at` (`waves.model.PivotLike`), which #12's `Pivot` is, so it was built before #12
  merged.
- **One scale per count, oriented upward.** Every length and ratio uses the count's degree scale
  (`waves.price_scale`): ln(price) on a log scale, price on a linear one; a downward pattern is
  negated (on a log scale that is the reciprocal price), so each rule is written once, for an
  upward pattern. Subwaves are measured in the parent count's scale too. Durations are seconds.
- **Ties follow the spec's formulas.** P2 > P0, P3 > P1, P4 > P1, zigzag B < 100% of A and C
  beyond A are strict: a double bottom exactly at the start of wave 1 rejects. Wave 3 is rejected
  only when it is strictly shorter than both waves 1 and 5. Inclusive bounds (flat B at least
  the minimum, at most 138.2%) allow a relative tolerance of 1e-9 for float noise.
- **A flat's wave B may retrace at most 138.2% of A**, taken from the spec's invalidation table
  ("practical limit; past it, recount as a new trend"); beyond it the count is rejected.
- **Flat variants are labels, not score targets.** Running: wave C ends short of A's end (the
  spec's definition, whatever B did); expanded: B retraces more than 105% of A; otherwise regular.
  B is scored against the nearer of the regular (0.9-1.05) and expanded (1.236-1.382) bands, and C
  against the nearer of 1.0-1.15 and 1.618, whatever the variant, so the score is continuous where
  the variants meet (two counts one price unit apart no longer rank at opposite ends). The running
  penalty applies only once C is complete.
- **Unfinished last wave.** A count's last wave may be in progress; its end is the current
  extreme (#12's provisional extreme, or a confirmed pivot that #20 says the wave may extend
  beyond). Rules then return pass, fail or pending: a level the wave must not cross fails at once
  (the extreme only moves further), a level it must still reach is pending (#20 keeps the count).
  Each rule reports its boundary price for #20's invalidation. The unfinished wave gets no
  guideline score and no subwave check; only complete waves are scored.
- **No look-ahead.** As of T a count may use pivots confirmed by T, and only its last point may be
  the provisional extreme. Finer pivots are cut at T and their provisional extreme is never used;
  bars are cut at bucket end <= T. `evaluate(..., as_of=T)` checks all three.
- **Subwaves.** A wave is checked on the next finer level's pivots inside it (which level is
  #20's choice), merged into alternating legs.
  - One leg (no finer pivots inside): unresolved, a penalty instead of a rejection (spec).
  - A five that shows only three legs: also unresolved, so penalised, not rejected (the owner's
    default; the strict reading of "subwaves must match" would reject it). A ZigZag at a fixed
    threshold can hide a subwave but cannot invent one, so too few legs is missing evidence, not
    counter-evidence.
  - Enough legs: they must group into the structure, else the count is rejected. A five groups
    into an impulse (P2 above the start, wave 3 beyond wave 1, no overlap, wave 3 not the
    shortest, no truncation inside a subwave); a three into a zigzag (B under 100%, C beyond A)
    or a flat (B between the flat minimum and 138.2%). The search for a grouping is exact (checked
    against brute force in the tests). P5 level with P3 is not truncated, as at the top level.
  - **v1 limitation, lifted by #23:** v1 has no diagonal or triangle fits. A five that fails only
    because wave 4 overlaps wave 1 (a possible diagonal), and a three of five legs or more with no
    zigzag or flat grouping (a possible triangle), are unresolved (the penalty), not rejected, so
    finer pivots cannot reject a count that is accepted without them. Such waves are left out of
    the subdivision guideline. The overlap hint applies only where a diagonal is possible: every
    five except an impulse's wave 3 (`diagonal_ok` in `SubwaveChecker.check`, set by `validate`;
    #23's diagonal fits must use the same flag). Subdivision scoring: a mismatch 0; unresolved with
    fewer legs than the structure 0 (a five showing three); other unresolved left out; exactly the
    structure's legs 1; more legs that group 0.75.
  - Unresolved penalty = `waves.unresolved_subwave_penalty` (0.10) × the share of complete waves
    that are unresolved.
- **A truncated fifth needs evidence.** P5 below P3 passes only when wave 5's finer legs group
  into a five; unresolved means rejected, because the spec allows truncation only "if wave 5
  subdivides into five".
- **Fibonacci closeness** uses the absolute distance to the nearest ratio (σ = 0.05), and 0 inside
  a preferred band. Wave 2: the closeness to 0.5 or 0.618, or half credit for closeness to the
  accepted band 0.382–0.786, whichever is higher.
- **Guideline definitions the spec leaves open** (module constants in `waves/guidelines.py`, to
  calibrate in M7):
  - Wave 3 "extended" means at least 1.618 × wave 1; only then is wave 5 = 1.618 × wave 1 not
    preferred.
  - Alternation: half for depth contrast (full when the retracements differ by 0.236 or more),
    half for time contrast (full when one takes twice as long), the time half only when the
    deeper wave is also the faster.
  - Channel: distance of P5 from the parallel of the 2–4 line through P3, in ATR(14) of P5's bar in
    the count's scale; score exp(−(d / 1 ATR)²).
  - Momentum: RSI(14) and MACD histogram on raw closes (mirrored for downward patterns): each
    peaks in wave 3 rather than waves 1 or 5, and at P5 the RSI is below its value at P3 and
    wave 5's histogram peak is below wave 3's. Each check is 1 or 0; the score is their mean.
  - Volume: mean volume per bar; score min(1, wave 3 / the larger of waves 1 and 5).
  - Subdivision quality: 1 when a wave shows exactly 5 or 3 legs, 0.75 for more legs that group
    correctly, 0 for a five showing three (or a mismatch); waves with one leg are left out.
  - Spike bars are left out of the guidelines' bars, as the ZigZag skips them.
- **Score** = weighted mean of the available guidelines and a neutral prior (a guideline missing
  from `waves.guideline_weights` weighs 1, 0 turns it off) minus penalties; not clamped, so heavily
  penalised counts still rank among themselves. Weight keys are checked against the guideline
  names (`domain.Guideline`, also the `score_breakdown` keys), and a weight must be finite and
  not negative.
- **Neutral prior.** mean = (sum(w*s) + w0*0.5) / (sum(w) + w0), `waves.score_prior_weight` w0 =
  1.0 (_calibrate_). #20 ranks complete and in-progress counts together, and a count with one
  complete wave has one guideline (or none): without the prior it scored 1.0 or, with an empty
  breakdown, 0.0 (minus the penalty), topping or leaving the ranking for reasons unrelated to fit.
  An empty breakdown now scores 0.5 (also with a prior weight of 0). Penalties are subtracted after.
- **Boundaries** that are a pivot's level (W2 start, wave 1's end, truncation's wave 3 end) are that
  pivot's raw price exactly, not recomputed through the scale.
- **New settings:** `waves.running_flat_penalty` 0.25 ("heavily penalised", the owner's default)
  `waves.unresolved_subwave_penalty` 0.10 and `waves.score_prior_weight` 1.0, all _calibrate_. The settings screen shows all
  three in the Waves page, Scoring group (`analysisFields.ts`, defaults JSON regenerated).
- **Synthetic generator** (`waves/synthetic.py`): Fibonacci-shaped impulses, zigzags and flats,
  subdivided to any depth (wave 2 a zigzag and wave 4 a flat, for alternation), with ratio noise
  on every ratio and duration and bar noise (a Brownian bridge kept inside each leg, so the
  labelled points stay the extremes), wave 3 volume 1.5×, a lead-in for indicator warm-up and a
  tail that confirms the last point. Points get an approximate `confirmed_at` (the next point's
  bar); #20 runs the real ZigZag on the bars. The channel guideline is not built into the paths:
  generated impulses score near 0 on it by design.
- **Golden counts:** the owner has not supplied them yet. `backend/tests/golden/waves/` holds the
  format and a fictional example; the case test skips until a `.json` file is added.
- **Owner questions** (defaults above until answered; the owner may change any of them):
  - Five to ten hand-labelled BTC wave counts for the golden tests (format in
    `backend/tests/golden/waves/README.md`).
  - Should a five that shows only three finer legs be rejected instead of penalised (default:
    penalised)?
  - How heavy is "heavily penalised" for a running flat (default 0.25 of a 0–1 score)? And the
    unchecked-subwaves penalty (default 0.10)?

## 2026-12-22 · Session profiles and session gaps (M2·1, #15)

- **Four session profiles**, all America/Chicago, from 2017-12-01: `cme-crypto` (BTC, MBT),
  `cme-equity-index` (ES, NQ), `cme-metals` (GC) and `cme-energy` (CL). All four close Friday 16:00 to
  Sunday 17:00 CT, with a daily break Monday to Thursday 16:00–17:00 CT. ES and NQ also had a Monday to
  Friday 15:15–15:30 CT halt until 2021-06-25 (CME removed it from 2021-06-28: its rule certification
  to the CFTC, filing 061421). Crypto from 2026-05-29: Monday to Friday 16:00–16:02 CT and Saturday
  02:00–04:00 CT, plus the one-time 16:00–16:30 CT window on 2026-05-29, when 24/7 trading began at
  16:30 (CME ClearPort notice 20260521). A window's `valid_to` is exclusive and applies to the local
  date the break starts on. The per-contract instruments keep a null profile and use their
  continuous series' profile. A schedule change is a new migration; the worker loads the calendar at
  start, so it needs a restart.
- **Holidays 2017–2027 are dated closures** in `session_holiday` (299 closures; energy and metals
  share theirs, so 414 rows). From 2026-05-29 crypto has none: CME's 24/7 trading includes holidays.
  Each row says how it was checked (`verification`): 6 against a CME notice, 14 against a broker or
  data-vendor notice (AMP, DTN), 254 against QuantConnect's Lean market-hours database and CME's
  pattern for that holiday, 3 inferred, and 22 provisional (the 2027 holidays, New Year's Day 2027
  included).
  **Unverified, 279 closures (387 rows: 351 `lean`, 3 `inferred`, 33 `provisional`):** every `lean`, `inferred` and `provisional` row
  (`select * from session_holiday where verification in ('lean', 'inferred', 'provisional')`).
  - Inferred, no source found: crypto Presidents' Day 2018-02-19 halt at 12:00 CT; ES/NQ early close at
    12:15 CT on 2023-07-03 and 2024-07-03.
  - Assumed absences: crypto traded normally on MLK Day 2022 (the DTN notice was unreadable) and on
    2018-12-05 (Bush day of mourning: CME's notice names only US equity index products).
  - 2027 is provisional: CME publishes each holiday's hours about two weeks ahead; a later migration
    corrects them.
  - The history command reports a wrong row: an anomaly (bars inside a closure), or an `unscheduled`
    stretch just before a scheduled close.
- **A closure is one break.** Windows and holidays that overlap or touch merge into one closure. Its
  kind is the highest of holiday, weekend, sat_maint, daily_maint. An equity holiday halt at 12:00 CT
  that absorbs the daily break is one holiday break.
- **Break prices** (spec: Gap module steps 2 and 5):
  - the last trade before is the close of the last real bar in the session before the closure; the
    first trade after is the open of the first real bar in the session after;
  - real means not a spike and not an MBT fill-in minute (`candle_fill`);
  - nothing is looked for beyond the adjacent sessions;
  - `ts_close`/`ts_reopen` are the scheduled times, which are stable keys; `last_bar_at`/`first_bar_at`
    say where the prices came from, and `notes` why a price is missing;
  - no look-ahead: a break is recorded only once its first trade after exists; until then it is
    pending. Once the next closure has started with no trade in between, it is recorded without
    one ("no trade in the session after"): that is still known without looking ahead.
- **A roll across a break** is measured on the new contract's own per-contract series (#10's ranks 0
  and 1) in the session before. If that contract did not trade there, the break is stored with no
  prior price and a note, logged, and makes no gap.
- **Anomalies.** A bar inside a scheduled closure means the schedule is wrong for that day: no break
  is recorded, and the worker and the history command log it.
- **Unscheduled breaks.** An empty stretch between two bars, minus the scheduled closures, of 15
  minutes or more (spec step 6) is an `unscheduled` row, bounded by the bars around it; it never makes
  a gap. Fill-ins and spikes count as trading here. Quiet early BTC futures and thin 24/7 weekends
  produce many; so would a worker outage longer than the 3-day poll catch-up, until a backfill and a
  history run.
- **Gaps.** Kinds, tiers and thresholds:
  - weekend and holiday breaks give `cme_session`, primary, at `min_session_gap_pct` (0.2%);
  - the 24/7 Saturday window gives `maintenance`, primary, at `min_maintenance_gap_pct` (0.15%);
  - daily breaks (the 2-minute crypto window, the old 1-hour break, the other markets' breaks and the
    old ES/NQ halt) give `maintenance`, minor, at 0.15%.

  Size is `|after − before| / before`, and a size equal to the minimum counts. `formed_at` is the
  close of the first bar after the break. Minor gaps keep `hidden = false`: `hidden` is for old FVGs,
  and the ledger (#18) hides the minor tier by default.

- **Fill scans (#16) start at `first_bar_at`.** `formed_at` is the close of the first bar after the
  break, `session_break.first_bar_at` + 1 minute. #16's fill scan must include the bar at
  `first_bar_at`, or a gap filled in its first minute is missed.
- **History and the worker.**
  - By default `gaps history` ends at the newest 1m bar minus the worker's 7-day rescan
    (`LIVE_RESCAN`): the worker owns the live window, so a new primary gap there still gets its
    `formed` event. An explicit `--end` overrides it.
  - Run `gaps history` before the worker with this code is first deployed. Otherwise the worker's
    first run emits `formed` for every primary gap of the past 7 days.
  - A history chunk that starts inside a closure (1 January, a weekend 1st) reads from before the
    closure, so history stores the same rows as the live path.
- **`gaps history` reads the Parquet archive** (#11, `OneMinuteHistory`: Postgres first, then the
  archive) so ranges older than the 90 days in Postgres work; without the archive's storage
  settings it logs a warning and reads Postgres only. The worker keeps reading Postgres (its window
  is 7 days). The detector reads before it writes, never inside a transaction.
- **Basis at formation** is the first price after minus spot at the same minute. Spot is the open of
  the `data.wave_series_btc` bar at that minute (BTCUSDT on Binance by default, so the basis includes
  the small USDT/USD spread), else the newest close in the 5 minutes before, else null. ES, NQ, GC and
  CL have no spot series: null.
- **Recompute and reconcile.**
  - After every CME poll that stored minutes, each profiled continuous series in `gaps.markets` is
    recomputed over the last 7 days. 7 days is more than the longest closure (73 h) plus the poll's
    3-day catch-up.
  - Older ranges change only through a backfill: run `swellchart-data gaps history` after one. History
    writes no events.
  - Rows are reconciled per instrument and range under advisory lock (15, instrument_id): unchanged
    rows are not written, vanished ones are deleted (with their gap), and only the settled span is
    touched (up to the first pending break and the last bar).
  - A gap whose zone, target, contract, kind or formation time changes is reset to open, so #16
    re-tracks it.
  - A threshold change applies to the rescanned week at once, and to older gaps after a history run.
- **`gap` events** are written only for primary gaps: `formed`, `revised`, `removed`. `ref_id` is the
  gap id, and the payload has the gap's fields and a `summary` for the tray.
- **`1d_session` bars.** One bar per CME trading session, from the scheduled reopen to the next
  closure that ends a trading day (`session_window.splits_day`), split per contract like other bars.
  - Daily breaks, weekends and holidays end a day. The ES/NQ 15:15 halt does not.
  - The 24/7 Saturday window does not either: weekend trading is assumed to belong to Monday's trade
    date.
  - A holiday-shortened session is its own bar (CME's trade date may merge it with the next day).
  - They are rebuilt with each run. `/candles` does not serve them yet (#18).
- **Trading hours.** CME feeds now get #6's stale check from their profile: stale after 2 × 15
  minutes of trading time without a new bar. `trading_hours_for` returns None for profiled
  instruments, and the worker passes the calendar.
- **No new settings.** The 15-minute unscheduled threshold and the 5-minute basis lookback come from
  the spec and the issue. The 7-day rescan is operational.
- **Not built:** fills and FVGs (#16), statistics, seed reconciliation and the gap API (#17), the
  ledger (#18), alerts (#26).
- **Owner questions, answered with the defaults** (reversible; the owner may change any of them):
  1. The unverified holiday rows are kept with their `verification` tag. Their close dates (the day
     a row starts, CT) are listed below; a wrong one shows as an anomaly or an `unscheduled`
     stretch in `gaps history --dry-run` and is fixed by a new migration.
  2. `1d_session` bars: the Saturday window does not split a session (weekend trading belongs to
     Monday's bar), and a holiday-shortened session is its own bar.
  3. The BTC basis is measured against `data.wave_series_btc` (BTCUSDT on Binance by default).
  4. A holiday midday halt (such as MLK Day 12:00 to 17:00 CT) is a primary `cme_session` gap, like
     any holiday closure.
  5. Every empty stretch of 15 minutes or more is an `unscheduled` break, in every market and era.
- **Unverified holiday dates** (279 of the 299 closures, which are 387 rows; a `GC/CL` closure is two rows, a
  metals and an energy row). Close date per tag and profile group:
  - `inferred`:
    - ES/NQ (2): 2023-07-03, 2024-07-03
    - BTC/MBT (1): 2018-02-19
  - `provisional`:
    - ES/NQ (11): 2026-12-31, 2027-01-18, 2027-02-15, 2027-03-25, 2027-05-31, 2027-06-18, 2027-07-05, 2027-09-06, 2027-11-25, 2027-11-26, 2027-12-23
    - GC/CL (11): 2026-12-31, 2027-01-18, 2027-02-15, 2027-03-25, 2027-05-31, 2027-06-18, 2027-07-05, 2027-09-06, 2027-11-25, 2027-11-26, 2027-12-23
  - `lean`:
    - ES/NQ (98): 2016-12-30, 2017-01-16, 2017-02-20, 2017-04-13, 2017-05-29, 2017-07-03, 2017-07-04, 2017-09-04, 2017-11-23, 2017-11-24, 2017-12-22, 2017-12-29, 2018-01-15, 2018-02-19, 2018-03-29, 2018-05-28, 2018-07-03, 2018-07-04, 2018-09-03, 2018-11-22, 2018-11-23, 2018-12-24, 2018-12-31, 2019-01-21, 2019-02-18, 2019-04-18, 2019-05-27, 2019-07-03, 2019-07-04, 2019-09-02, 2019-11-28, 2019-11-29, 2019-12-24, 2019-12-31, 2020-01-20, 2020-02-17, 2020-04-09, 2020-05-25, 2020-07-03, 2020-09-07, 2020-11-26, 2020-11-27, 2020-12-24, 2020-12-31, 2021-01-18, 2021-02-15, 2021-04-02, 2021-05-31, 2021-07-05, 2021-09-06, 2021-12-23, 2022-02-21, 2022-04-14, 2022-05-30, 2022-06-20, 2022-07-04, 2022-09-05, 2022-12-23, 2022-12-30, 2023-01-16, 2023-02-20, 2023-05-29, 2023-06-19, 2023-07-04, 2023-09-04, 2023-11-24, 2023-12-22, 2023-12-29, 2024-01-15, 2024-02-19, 2024-03-28, 2024-05-27, 2024-06-19, 2024-07-04, 2024-09-02, 2024-11-28, 2024-11-29, 2024-12-24, 2024-12-31, 2025-01-20, 2025-02-17, 2025-04-17, 2025-05-26, 2025-06-19, 2025-07-03, 2025-07-04, 2025-09-01, 2025-11-27, 2025-11-28, 2025-12-24, 2025-12-31, 2026-02-16, 2026-04-03, 2026-05-25, 2026-06-19, 2026-07-03, 2026-09-07, 2026-12-24
    - GC/CL (97): 2016-12-30, 2017-01-16, 2017-02-20, 2017-04-13, 2017-05-29, 2017-07-04, 2017-09-04, 2017-11-23, 2017-11-24, 2017-12-22, 2017-12-29, 2018-01-15, 2018-02-19, 2018-03-29, 2018-05-28, 2018-07-04, 2018-09-03, 2018-11-22, 2018-11-23, 2018-12-24, 2018-12-31, 2019-01-21, 2019-02-18, 2019-04-18, 2019-05-27, 2019-07-04, 2019-09-02, 2019-11-28, 2019-11-29, 2019-12-24, 2019-12-31, 2020-01-20, 2020-02-17, 2020-04-09, 2020-05-25, 2020-07-03, 2020-09-07, 2020-11-26, 2020-11-27, 2020-12-24, 2020-12-31, 2021-01-18, 2021-02-15, 2021-04-01, 2021-05-31, 2021-07-05, 2021-09-06, 2021-12-23, 2022-01-17, 2022-02-21, 2022-04-14, 2022-05-30, 2022-06-20, 2022-07-04, 2022-09-05, 2022-11-25, 2022-12-23, 2022-12-30, 2023-01-16, 2023-02-20, 2023-04-06, 2023-05-29, 2023-06-19, 2023-07-04, 2023-09-04, 2023-12-22, 2023-12-29, 2024-01-15, 2024-02-19, 2024-03-28, 2024-05-27, 2024-06-19, 2024-07-04, 2024-09-02, 2024-11-28, 2024-11-29, 2024-12-24, 2024-12-31, 2025-01-20, 2025-02-17, 2025-04-17, 2025-05-26, 2025-06-19, 2025-07-04, 2025-09-01, 2025-11-27, 2025-11-28, 2025-12-24, 2025-12-31, 2026-01-19, 2026-02-16, 2026-04-02, 2026-05-25, 2026-06-19, 2026-07-03, 2026-09-07, 2026-12-24
    - BTC/MBT (59): 2017-12-22, 2017-12-29, 2018-01-15, 2018-03-29, 2018-05-28, 2018-07-03, 2018-07-04, 2018-09-03, 2018-11-22, 2018-11-23, 2018-12-24, 2018-12-31, 2019-01-21, 2019-02-18, 2019-04-18, 2019-05-27, 2019-07-03, 2019-07-04, 2019-09-02, 2019-11-28, 2019-11-29, 2019-12-24, 2019-12-31, 2020-01-20, 2020-02-17, 2020-04-09, 2020-05-25, 2020-07-03, 2020-09-07, 2020-11-26, 2020-11-27, 2020-12-24, 2020-12-31, 2021-01-18, 2021-02-15, 2021-04-02, 2021-05-31, 2021-07-05, 2021-09-06, 2021-11-25, 2021-11-26, 2021-12-23, 2022-04-14, 2022-11-25, 2022-12-23, 2022-12-30, 2023-11-24, 2023-12-22, 2023-12-29, 2024-03-28, 2024-11-29, 2024-12-24, 2024-12-31, 2025-04-17, 2025-07-04, 2025-11-28, 2025-12-24, 2025-12-31, 2026-04-03
- **Build notes** (where the code differs from the plan's assumptions):
  - The `1d_session` bars are written through the candle store (`replace_range`, its own
    transaction after the break reconcile), so the candle data version and change log (#12) stay
    right. The break and gap reconcile is one short transaction under lock (15, instrument id);
    the two never overlap, and no transaction holds a second pool connection.
  - The calendar reads an 8-day margin on each side of a query, so closures that merge with a
    holiday are always whole.

## 2026-12-22 · 1m archive and retention (M1·4, #11)

- **Owner decisions.** The chart shows no 1m bars older than 90 days (`/candles?tf=1m` serves only
  Postgres; its timeframes start at 15m). No second copy of the archive for now: Supabase Storage is
  the only copy of 1m history older than 90 days (crypto can be fetched again; CME costs Databento
  money, so revisit before #10's backfill).
- **Layout.** One Parquet file per instrument and UTC calendar month in the private bucket
  `candles-archive` (already declared in `supabase/config.jsonc`):
  `1m/<instrument key>/<yyyy>/<yyyy-mm>.<16 hex>.parquet`, the hex being the start of the rows
  checksum. Per-contract CME series and continuous series are both instruments, so both use it; a
  continuous series keeps `contract_symbol` on every row. Columns are the candle frame's, sorted by
  minute, zstd, written and read by Polars (no DuckDB).
- **Two checksums per file**, recorded in `candle_archive` with the row count, first and last minute
  and size: sha256 of the stored bytes, and sha256 of the rows in a fixed canonical form
  (`swellchart-1m-v1`, pinned by a golden test). Changes are detected on the rows, so a Polars
  upgrade that writes other bytes rewrites nothing.
- **Verified means read back.** A `candle_archive` row exists only after its object was uploaded,
  downloaded again and checked (bytes checksum, schema, row count, rows checksum, every minute in
  the month). Objects are never overwritten: a changed month goes to a new path, the row moves to it
  with a compare-and-set, then the old object is deleted.
- **When a month is archived:** complete UTC months, once over for `data.archive_after_days`
  (7 days, after the 72-hour hole re-fetches); never the current month. While any of a month's 1m
  rows are still in Postgres, each run compares them with the archive (rows checksum, no download)
  and writes a new version when they changed: Postgres rows win; archived rows no longer in
  Postgres are kept.
- **Retention cutoff:** 1m rows before the Monday 00:00 UTC of the week that holds the run's day
  minus `data.one_minute_days_in_postgres` (90) days. Whole weeks only: a rebuild
  (`CandleService.rebuild`, used by backfill steps and `swellchart-data repair`) replaces every
  higher bar of a week from that week's 1m bars, so a week left partly deleted would lose its
  Monday's 15m to 1d bars and get a wrong 1w bar. With a Monday cutoff the week that holds it is
  whole, and flooring also keeps the cutoff at or before the resampler's own cutoff (`_resample`),
  so a higher bar that can still be rebuilt never loses a minute. The cutoff therefore moves once a
  week. #46 makes `rebuild` replace only the buckets at or after the first base bar when higher
  bars exist before it. Here it is extended the same way at the end of a week: when a stored bar
  of the lowest higher timeframe lies wholly after the last base bar's bucket (the later 1m bars
  are gone), only the buckets that the remaining base bars cover completely are replaced. Together
  with the Monday cutoff this keeps a rebuild from destroying higher bars whose 1m bars are
  archived, as long as nothing re-inserts minutes around a gap: a run deletes no month of an instrument after
  one in which rows older than the cutoff remain (a failed upload, a corrupt archive, a skipped
  delete); later months are still archived, and the next run catches up. Without that rule a
  failed August would leave the week of Aug 31 with only its Aug 31 minutes while September was
  deleted, and a backfill step of August's last week would cut the week's higher bars.
- **Deletion rule.** In one transaction holding the instrument's ingest lock (advisory 6), the
  month's archive row must still be the version this run downloaded and checked, and every row to
  delete must equal its archived row in all eight columns, floats exactly (the transaction sets
  `extra_float_digits = 3`, as the local stack rounds to 15 digits otherwise). Otherwise the month
  is skipped and handled by the next run. Live ingest waits at most for one month's comparison. The
  delete takes no second pool connection and does no storage I/O inside the transaction.
- **A delete job, month by month,** in short separate transactions, as decided in M0.
- **Compaction (beyond the issue).** Deleting rows does not shrink a partition, and a past month's
  partition never receives new 1m rows to reuse the space, so without it the database would not
  get smaller. Once a month lies wholly before the cutoff and rows were deleted from it since its
  last compaction, the job runs `VACUUM (FULL, ANALYZE)` on that partition (found with
  `partman.show_partition_name`), under a 1-second lock timeout. It takes an exclusive lock on that
  one partition for about a second when idle. While it waits for a lock (a long reader) every
  query the planner cannot prune away from that partition (for example an ingest's `latest_ts`)
  waits behind it, so a busy partition ends the night's compaction: no other partition is tried,
  and the next night retries. Tracked in `candle_compaction`.
- **Backfills.** A backfill step stores a chunk of 1m bars and then rebuilds the chunk's higher
  bars from them; a delete in between would leave them incomplete. Each `BarBackfill` step and each
  `swellchart-data repair` week therefore runs inside `hold_backfill_locks` (advisory lock
  (11, instrument id) on one dedicated connection); each `CmeBackfill` step holds the locks of the
  continuous series and of every stored contract of the product, which it also stores and rebuilds.
  A step rebuilds its dependents too (instruments that list it as a spike peer); their delete is
  covered because it try-locks the instrument's own peers, so it is skipped while the step holds
  the lock. Do not end a backfill or repair inside an archived week at a month boundary (an
  explicit `--end` in the middle of a week whose earlier part is archived): the week is then
  rebuilt whole from the minutes on both sides of the gap and loses that part's higher bars. A
  normal run walks whole weeks up to now. The retention delete skips an instrument while any of
  its locks is held. A contract
  first created during a step is not locked by it (a delete needs an archived month first, so only
  a night's run right inside the step could meet it). As a second guard
  `backfill_progress.updated_at` is stamped with the time of each step (it used to be the run's
  start), and the delete also skips an instrument stored to within
  `data.archive_backfill_quiet_minutes` (60). Archiving itself still runs. `CmeIngest` takes the
  bar before a window from `OneMinuteHistory.last_before` when Postgres no longer has it (inside
  the step's backfill lock, which sits on its own connection, but never inside a `CandleSession`),
  so a roll at the first bar of an old window is still seen.
- **Backfill every venue first.** A peer backfilled after its partner's minutes were archived cannot
  recheck their spike flags, and `swellchart-data repair` sees only minutes still in Postgres.
  **`BTC@cme-continuous` is backfilled before the first archive run** deletes Binance's and
  Bybit's old 1m bars: its spike check reads those peers from Postgres only (a bar no peer can
  check is not flagged). If it is backfilled after the archive anyway, its minutes older than
  90 days are not spike-checked, and a bad print stays in the 15m to 1w bars (buying that history
  again from Databento is the only fix). The other CME series have no such peers and can be
  backfilled after the archive.
- **One archive run at a time** (advisory lock (12, 0)): the worker's job and `swellchart-archive
run` never overlap.
- **Direct or session-mode connection required.** Everything else in the repo uses only
  transaction-scoped state (`pg_advisory_xact_lock`, `set local`) and works behind any pooler; the
  archive keeps session state across statements (the run lock (12, 0), the backfill locks (11, id),
  and the compaction's `lock_timeout`). Behind Supabase's transaction pooler (port 6543) two
  statements can run on different backends: a lock would stay held on one and be released on
  another, and a `VACUUM FULL` could run without its timeout. `DATABASE_URL` for the worker,
  `swellchart-archive` and `swellchart-data backfill` / `repair` / `cme backfill` (every backfill
  step takes the lock) must be the direct connection or the session pooler (port 5432). The run
  lock, the backfill locks and the compaction refuse a `DATABASE_URL` on port 6543 outright, and
  also check `pg_backend_pid()` twice on their connection: that second check is best effort (a
  pooler that hands an idle client the same server connection again passes it). The commands print
  the error and exit 1.
- **The candle data version (#12) does not move on the retention delete.** It is plain SQL in
  `PostgresArchiveStore`, not a `CandleSession` write, and marks its transaction
  (`swellchart.retention = on`) for any future trigger. It changes no bar `OneMinuteHistory`
  returns and no 15m or higher bar, so swings must not see a change. Re-inserting old 1m rows
  (a re-backfill) still bumps it.
- **History reader** (`swellchart.data.history.OneMinuteHistory`): 1m bars for `[start, end)`, oldest
  first, in the candle schema, from Postgres and the archive; Postgres wins for a minute in both.
  Per month it reads Postgres first and the archive row second, so a delete in between never hides
  a minute. A missing object makes it re-read the row once; a corrupt file raises instead of
  returning partial data. `iter_months` gives one month at a time (backtester, gap backfills); the
  last 3 months read are cached in memory. It opens its own pool connections, so it must not be
  called while the caller holds a pool connection in a transaction (a `CandleSession`, or #12's
  swing session); an advisory lock on a dedicated connection (`hold_backfill_locks`) is fine:
  read before opening the session, or add a variant that takes the
  caller's connection when a reader inside a session needs it.
- **Storage access** through Supabase Storage's REST API with the service-role key from the
  environment, as `swellchart-admin` uses Auth; never in the browser, and no Storage policy exists.
  Each run checks the bucket: it creates it private when missing (hosted projects) and refuses to
  run when it is public. Network errors, 429 and 5xx are retried 3 times; older Storage versions
  report 404 and 409 as HTTP 400 with a JSON `statusCode`, which is mapped too.
- **Worker job** `archive_1m`, nightly at 03:30 UTC, one instrument and one month at a time (at most
  44,640 rows), only when `DATABASE_URL`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are set.
  After the first full backfill, run `swellchart-archive run` from a terminal once (years per
  instrument).
- **`swellchart-archive`:** `run`, `status`, `verify` (downloads and checks every file), `read`.
- **A corrupt archive** of a month still whole in Postgres is rebuilt from Postgres. When part of
  the month exists only in the file, the month fails and no later month of that instrument is
  deleted until it is fixed (the earlier ones already were); re-backfill it and run
  `swellchart-archive run KEY --replace-corrupt`. A rewrite of a damaged file is refused unless
  the month in Postgres covers the old record (at least its row count, starting no later than its
  first minute), so a replacement can never shrink the archive. A damaged object is never deleted: it is
  moved under `corrupt/` in the same bucket (also a bad leftover of a crashed upload).
- **Left out:** `candle_hole` rows stay in Postgres; objects orphaned by a crash between upload and
  record are not cleaned up (a retry with the same rows reuses them).
- **Tests:** CI's database job runs `tests/test_archive_pg.py` with the other `tests/test_*_pg.py`.
  `tests/test_archive_supabase.py` runs only against a local stack.
- **Swing detection (#12).** `MinuteOrder` reads 1m bars from Postgres only and must stay inside
  the swing session, which holds one pool connection in a transaction; `OneMinuteHistory` opens its
  own pool connections and so cannot be called there. Wiring `MinuteOrder` to the archive reader
  is left for later (a variant of the reader that takes the session's connection, or a read before
  the session opens). Until then a bar older than 90 days with no stored order uses the OHLC rule
  (the order decided while its minutes existed is kept in `bar_order`).
- **Float reads.** Every read of `PostgresArchiveStore` goes through `db.exact_connection`
  (#41), as the other stores do.

## 2026-12-22 · Swing detection, review round 2 (#12)

- **1m bars are read in bounded windows.** `MinuteOrder` reads the 1m bars of the asked bar and
  the 7 days after it, and replaces that window when a bar outside it is asked, so a feed over
  years of 1m history holds one week of it at a time (10,080 rows) instead of all of it. Each
  decision is kept for the run, so the second and third level read nothing. The series' first
  stored 1m bar is read once per run: bars before it never query (the minutes are gone) and use
  the stored order, else the OHLC rule. #11 moves older 1m bars out of Postgres; this stays
  correct, and reading them back from the archive is left for later (see the 1m archive entry).
- **The minutes win over a stored order.** When a bar's minutes are stored they decide, and the
  order is saved again if it changed (`bar_order`). The stored order is for bars whose minutes
  are gone. A late minute that reaches a bar's high or low changes no candle value, so it moves
  no version, but a later rebuild now sees it.
- **A revision resumes from a checkpoint, not from the start.**
  - `candle_change (instrument_id, tf, version, first_ts)` (migration `20261222000701`) records,
    for every version bump, the oldest bar the write changed. Only a different o, h, l, c, spike
    flag or contract counts: volume-only writes bump nothing, so they cost swings nothing. The
    log keeps 30 days; a reader whose version is older than the log starts over.
  - `swing_checkpoint` (migration `20261222000702`) holds a level's whole state after the last bar
    of each UTC day, written when the next day's first bar is fed, kept 30 days behind the level's
    last bar.
  - A level whose stored version differs takes `first` = the oldest change since that version
    (for BTC on 1d and 1w, of the Bitstamp history series too: the level stores both versions).
    If `first` is after the last processed bar, nothing it used changed: it goes on incrementally.
    Otherwise it restores the latest checkpoint before `first` (and not after the dispatched bar),
    deletes its pivots confirmed after that checkpoint's bucket end and its provisional, drops the
    newer checkpoints and replays the bars after it up to the newest bar it had reached. With no
    such checkpoint (a backfill, a revision over 30 days old) it rebuilds from the first bar.
    Consumers see `rebuilt`, as for a full rebuild.
  - A rebuild also writes the checkpoints of its last 30 days. No checkpoint is taken between two
    bars of one bucket (a futures roll week has two segments in one), and a restore with no bar
    after it takes the rebuild path.
  - The bars an incremental run feeds are read inside the session, after the version read.
  - `read_candles` and `read_tail` order by `candle.ts_open`, not the output alias, so the primary
    key's index order is used instead of a sort of the whole series.
- **`candle_version` accepts `1d_session`,** like `candle`, so a write to that series can bump it.
- **Every Postgres store opens its connections through `exact_connection`** now, #42's included
  (backfill progress, perp facts, dispatch watermarks, the settings stores).

## 2026-12-21 · Swing detection (M3·1, #12)

- **Sensitivity → degree → price scale.** Coarse uses the timeframe's higher default degree and
  medium its lower one (spec: Degrees and timeframes). Fine checks subwaves, so it sits one degree
  below medium, with Minuette as the floor (the owner confirmed this default). The scale is
  `waves.price_scale[degree]`. By default only 1w coarse and medium and 1d coarse are log.
- **Thresholds.**
  - The ZigZag reads only `swings.sensitivity` (per timeframe). `swings.atr_multiples` and
    `swings.percent_levels` are the spec's menu and are not read.
  - Values are validated ("6atr", "35%": positive, percent below 100), so a bad value cannot stop
    the worker.
- **Percent thresholds are not log-symmetric (owner decision).** A threshold of X% means price
  moves X% from the extreme, in price terms, in either direction: a high is confirmed after a fall
  to `high × (1 − X)` or lower, a low after a rise to `low × (1 + X)` or higher. This is the usual
  ZigZag convention, and it is the same on a log level and a linear one. So a 35% level confirms a
  high after a 35% fall, not after a 25.9% fall. The degree's scale still applies to ATR-mode
  thresholds and to every length and ratio measured from the pivots later (Fibonacci, #19).
- **ATR mode measures in the level's scale.** A linear level uses ATR(14) of prices and compares
  price differences. A log level uses ATR(14) of ln prices (TR from ln h, ln l and the previous
  ln close) and compares ln-price moves.
- **The ATR threshold is fixed when an extreme is set (owner decision).** It is k × ATR(14)
  including the bar that set the extreme, so a later ATR change neither confirms nor delays it. The
  alternative, the current bar's ATR, could confirm a pivot without price moving. Reversals are
  inclusive, with a relative tolerance of 1e-9 for float noise.
- **One pivot per bar, confirmed only by a later bar.**
  - `confirmed_at` is the confirming bar's close time (its bucket end), not its open. That is when
    the worker knows, so `confirmed_at <= T` is safe at any T, also inside a higher bar.
  - A swing that starts and ends inside one bar is dropped: it is below the timeframe's resolution.
- **Intrabar order.**
  - It is used only when the order changes the result: a bar that extends the provisional extreme
    and also reverses it by the threshold (before the first pivot, a bar where the two orders
    differ).
  - The order comes from the bar's 1m data: non-spike minutes of the bar's contract run, comparing
    the first minute at the bar's high with the first at its low.
  - When the 1m data cannot decide (missing, holes, both in one minute), the open's proximity
    decides: an open nearer the high means the high came first; with the open exactly in the
    middle, a bearish bar counts as high-first. This is a common backtesting convention.
  - 1m bars stay in Postgres for 90 days; the order decided while they exist is stored (below), so
    only bars that were never decided from 1m data use this rule. Wiring `MinuteOrder` to #11's
    archive reader is left for later, so until then a bar older than 90 days with no stored order
    uses it too.
- **The start.** No pivot exists until the first reversal: the highest high and the lowest low are
  tracked, and the first one reversed becomes the first pivot. In ATR mode, the first 13 non-spike
  bars only warm up the ATR. Until the first pivot there is no provisional extreme.
- **Spike bars** are skipped completely: no extremes, no confirmations, no ATR update.
- **Storage.**
  - `pivot` holds every confirmed pivot and one provisional row (`confirmed_at` null) per level.
  - The new `swing_state` table (migration `20261222000700`) holds the ZigZag state in float
    columns, so the incremental update resumes bit-exactly. Connections ask for
    `extra_float_digits = 3`, because a server may send floats with only 15 digits.
  - Writes take advisory lock (7, instrument × timeframe).
- **When a level is recomputed from the start:**
  - no state;
  - a changed threshold, scale, ATR period or algorithm version (`ZIGZAG_VERSION`);
  - the candle **data version** moved (see below) or the last processed bar's values changed, and
    no checkpoint lies before the oldest change (otherwise the level resumes from one: 2026-12-22);
  - the data window not reaching the last processed bar (downtime).

  Otherwise only the new bars are fed. A bucket dispatched again with unchanged data costs nothing.
  A rebuild reads every closed bar up to the newest one the level had reached, not just the
  analysis window.

- **The candle data version** (new table `candle_version`, migration `20261222000701`, kept by
  `CandleSession.upsert` and `replace_range`, so every writer is covered). It counts writes that
  change bars **behind the newest stored bar** of a series: an insert (a backfill, in any
  direction), a revised value or a delete. Appends and rewrites of the newest bar (a forming
  bucket) do not count, and a write that stores what is already there does not count. Each level
  stores the versions it was built from (the BTC wave series' and its Bitstamp history's) and a
  fingerprint of its last bar, which covers a revision of the newest bar. A different version
  makes the level look up where the oldest change is: after its last bar it feeds on, else it
  resumes from a checkpoint, else it rebuilds (2026-12-22). A burst of revisions (one spike
  recheck revises about 14 buckets) is handled once: the first dispatch replays, and the rest see
  the stored version. The bars an incremental run feeds are read inside the session, after the
  version, so a write between the data step and the session is fed and not lost.
- **Dispatch as of an older bar.** The result is as of the dispatched bar, with no look-ahead. But
  the stored table never moves backwards: a rebuild keeps feeding to the newest bar the level had
  reached, and an unchanged older bucket changes nothing (its provisional extreme is derived from
  the last pivot confirmed by then).
- **Locks and connections.** The swings step takes advisory lock (7, instrument × timeframe), one
  per series, and does every read on the session's own connection, because a second pool
  connection under a lock can starve the pool (as the ingest service already notes).
- **Intrabar orders are persisted.** An order decided from stored 1m bars is saved in `bar_order`
  (with the bar's high and low it was decided for) and used when the bar's 1m bars are gone, so results as of
  an earlier time stay the same after the 1m bars are deleted. A revised bar is decided again.
  Bars with no 1m data and no stored order use the OHLC rule and are not saved. The 1m bars are
  read in bounded windows (see 2026-12-22).
- **Float reads.** Every Postgres store opens its connections through `db.exact_connection`, which
  sets `extra_float_digits = 3` for the transaction: the local Supabase stack sends floats with 15
  digits, so 100.00000000000001 came back as 100.0. Reads stay text, which is exact with that
  setting; only the pivot `COPY` of a rebuild is binary (the fastest way in).
- **The `swings` step result:** per level, the pivots confirmed by `as_of` inside the analysis
  window, the provisional extreme, the pivots this run confirmed, and whether it rebuilt.
  `any_new_pivot` tells the wave search to rerun.
- **For #9 and #10:** dispatch a bucket when it closes, and a revised older bucket as its own run.
  Repeats and retries with unchanged data are free; a revision replays once, from a checkpoint.
- **`GET /pivots`** (new; added to the spec's API table).
  - It takes `instrument`, `tf` (15m and above), an optional `sensitivity`, `start`/`end`
    (half-open), `as_of` and `limit` (default 1000, max 5000; the latest ones, oldest first, with
    `has_more`).
  - Without `as_of` it includes the provisional extreme, flagged. With `as_of` it returns only
    pivots confirmed by then.
  - Each level carries the threshold its pivots were computed with, its degree and its scale.
- **No Realtime event for pivots** yet: the chart refetches `/pivots` when its timeframe gets a new
  bar. #18 can add a `pivot` event type if that is not enough.

## 2026-12-22 · Dispatch follow-ups (#9)

- **A batch of runs ends at the newest `as_of`.** After a lane's batch, a timeframe whose last
  successful run was an older bar than its newest run (a revision ran last) runs the newest bar
  again. The decision is made after the whole batch, so a revision and a newer close in one batch
  end on the close. The last run's `as_of` per timeframe is kept in memory next to the watermark;
  if the re-run fails, the 5-minute catch-up queues the newest bar again under the backoff.
- **A pending revision keeps its oldest value.** `dispatch_watermark.revised_from` takes the older
  of the stored and the new value, and is cleared only by the run of that very value
  (`where revised_from = ran`). A newer revision is not queued while an older one waits out a
  backoff (it runs first and covers the newer one), but is while the older one is running.
- **Running bars are not queued again.** The lane remembers the bars it is running; a catch-up
  skips them. After a successful run the lane's other failed bars may retry at once (the database
  is evidently back), and failures of the same timeframe's older bars are forgotten.
- **`rebuild` of a partly archived week** (#11 relies on this): a week counts as partly archived
  only when a stored bar of the lowest higher timeframe lies wholly before the bucket of the
  week's first base bar. Then only the higher buckets that start at or after that first bar are
  replaced; a bucket that straddles it, such as the week's 1w bar, is left as it is, because the
  earlier part exists only as higher bars. Otherwise the week is rebuilt whole, which covers a
  new listing (first bar mid-day, nothing stored before it) and a week that only lacks its first
  minutes (the stored 15m bar of that day is not before the first bar's bucket). A week with no
  base bars at all is left alone.
- **A restart can leave a lane on a revision's `as_of`.** The last run's `as_of` per timeframe is
  kept in memory, so after a restart a lane whose last run was a revision is not re-run on the
  newest bar until the next close of that timeframe.
- **A failure's backoff is reset at most once** after a success (a flag in its entry), so a bar
  that keeps failing keeps backing off instead of retrying after every success.

## 2026-12-22 · CME futures through Databento (M1, #10)

Written without a Databento key: nothing here has run against the real API. The owner's `swellchart-data
cme check` is the first real test (README, "CME futures (Databento)"). The first five defaults below
are the planner's, in place until the owner changes them.

- **Roll rule: volume, Databento's `v`** (`ES.v.0`). TradingView's support page says its continuous
  futures switch when the next contract's daily volume exceeds the current one's, and the spec tracks
  fills on the series traders see (BTC1!). Databento's `v` ranks contracts by the previous day's
  volume, so the series switches the day after the next contract out-trades the old one. Prices are
  unadjusted. This replaces #6's assumption of a calendar front month. Changing the rule (`c`, by
  expiry) means a new, paid backfill. _Owner default; the owner may change it._
- **Per-contract series are ranks 0 and 1** (`ROOT.v.0`, `ROOT.v.1`), kept for the whole history: the
  front month and the next contract, the two that matter at a roll (gap detection step 5 needs the
  new contract's prices before the break). They are unwatched `future` instruments
  (`BTCZ2026@cme-future`) listed in `futures_contract`; the continuous instrument holds rank 0 with
  `contract_symbol` on every bar. Rank 1 adds about half again to the cost and rows; keeping it only
  around rolls would change this. _Owner default; the owner may change it._
- **Budgets: $25 per backfill run, $10 per month of live polling.** Invented defaults that protect
  the owner until they set a budget (spec: open question "Budget for Databento"): small runs pass,
  the full history needs an explicit `--max-cost`. _Owner default; the owner may change it._
- **No Databento Live.** The spec uses it only if subscribed, and gap fills need no sub-minute
  latency, so CME data arrives through the 15-minute poll. _Owner default; revisit if they subscribe._
- **The full backfill runs after #11** (Parquet archive, 90-day 1m limit): about 30 to 40 million rows,
  4 to 6 GB with indexes, would otherwise sit in Postgres. Check the Supabase disk first if it runs
  earlier. _Owner default._
- **`contract_symbol` is root + month code + four-digit year** (`ESZ2027`), as on TradingView. CME's raw
  symbols use one digit (`ESZ7`), and our range holds both the 2017 and the 2027 contract with that
  name. The raw symbol is kept in `futures_contract`. A one-digit year is read as the first year, not
  before the month the symbol was seen in, that ends in the digit.
- **Contracts come from Databento's definitions**, fetched by instrument id the first time an id
  appears, from the day before it. The free symbology endpoint is the fallback; such contracts get the
  root's tick and multiplier and are not checked. CME may reuse ids, so a stored contract matches an
  id only until a day after its expiration.
- **Tick sizes and multipliers are checked against the definitions** (`min_price_increment`,
  `unit_of_measure_qty`) for every new contract, which #6 asked for. A mismatch is logged and shown by
  `swellchart-data cme check` (exit 1), and the contract takes Databento's values. The continuous
  instruments change only by migration, after the owner looks at the mismatch.
- **Contract rolls.** A `contract_roll` row is written for every change of `contract_symbol` in the
  continuous 1m series: `ts` is the new contract's first bar, the prices are the old contract's last
  close and the new one's first open. Rolls are recomputed and replaced for every window stored, so
  re-runs add none twice. With the volume rule the series can roll back to an earlier contract; such a
  roll is stored and logged as a warning.
- **MBT fill-in.** MBT's front month fills a minute missing from BTC's continuous series only when the
  MBT contract has the same expiry as the BTC contract around it (before and after, or before on the
  same UTC date at the edge of a window: Databento's mapping changes only between dates). The bar is
  stored under the BTC contract's symbol with MBT's prices and zero volume, and every filled minute is
  in `candle_fill`. A real BTC bar replaces a fill-in (and its row is deleted). Per-contract series
  are never filled and MBT is never stored. #15 must skip `candle_fill` minutes when it takes the
  prices around a break, so MBT is never a source of gaps.
- **Every Databento data request is estimated first** (`metadata.get_cost`, free) and logged in
  `databento_cost`, with purpose, budget and outcome. Budgets add up the estimates of pending, fetched
  and failed requests: Databento's estimate, not its invoice. A backfill estimates the whole range
  before its first request (`--estimate` stops there, free); it then stops if its requests go over.
  Definition requests are not in that plan (they cost cents), so a run may spend up to $0.10 beyond its
  budget on them. A retried request is estimated and logged once, not per attempt: the retry sits
  inside the guard.
- **Live CME data is a 15-minute poll of the historical API**, at :02, :17, :32 and :47 UTC. Each poll
  asks from 15 minutes before the newest stored bar up to the dataset's available end, at most 3 days
  (older holes need the backfill). Minutes already stored with the same values are not ingested again
  (as for crypto), so the overlap revises no closed bar. Closed 15m and higher bars of the continuous
  series go through #9's dispatcher, one lane per watched CME key; the feed's cadence is 15 minutes;
  stale checks for CME wait for #15's trading hours.
- **Backfill.** `swellchart-data cme backfill` works one UTC week per step and records progress in
  #9's `backfill_progress` for the continuous instrument. It does not use #9's `BarBackfill`, which
  stores one instrument per request; a CME request fills the continuous series, its contracts, fills
  and rolls. Starts: BTC 2017-12-17, its first session; the others 2017-12-01; MBT from 2021-05-02.
  It is kept apart from the crypto `backfill` because it costs money. Exit code 3 means over the budget.
- **Nothing runs without `DATABENTO_API_KEY`.** The worker skips the CME job, and the paid commands exit
  with an error. `cme status` reads only the database.
- **Negative prices are rejected.** CL traded below zero on 2020-04-20; #6's data-quality rules (and
  the `candle` check `l > 0`) reject those bars, so CL has missing minutes there. They are logged, as
  every rejected bar is.
- **Not built:** session profiles and gap detection (#15), fills across rolls (#16), the archive
  (#11), a chart screen (#14).

## 2026-12-22 · Chart screen (UI·3, #14)

- **No separate mockup** (decided by the orchestrator): the chart is designed from the spec; its stories
  in both themes and the screenshots stand in for the mockup.
- **Pickers are the shell's.** The watchlist and timeframe picker (rail, header, market sheet) already
  set `useUi`; the chart reads them and adds no second picker. The scenario picker comes with #21.
- **Candles load in two queries.** History is an infinite query (`['candles', key, tf, 'history']`):
  the latest 1,000 bars first, then 5,000 older bars per page with `end` = the oldest `ts_open` loaded,
  when the view comes within 200 bars of the oldest one; at most **50,000 bars per chart** (owner
  decision), after which the left edge is fixed. A small query (`[…, 'recent']`, latest 200 bars) is
  polled every minute without a live stream and every 5 minutes with one, and after the stream
  reconnects. If more than 200 bars arrived since the first page, history is reloaded from its first
  page. Stored bars win over stream bars for closed bars.
- **A Realtime rejoin skips the history query** (`meta.refetchOnRealtimeReconnect: false`, honoured in
  `features/live/realtime.ts`): refetching every page of 50,000 bars on each phone wake-up is wasteful;
  the recent query covers what changed.
- **Live candles come from public kline streams, no key**, behind one `LiveSource` interface
  (`features/prices/sources.ts`):
  - Binance spot (`BTCUSDT@binance-spot`, the wave series):
    `wss://data-stream.binance.vision/ws/btcusdt@kline_<tf>`; our interval names equal Binance's.
  - **Bybit perpetual** (owner decision, overriding the plan's "Closed bars"):
    `wss://stream.bybit.com/v5/public/linear`; after the socket opens we send
    `{"op":"subscribe","args":["kline.<interval>.BTCUSDT"]}` and `{"op":"ping"}` every 20 s (Bybit
    drops idle connections). Intervals: 15m→`15`, 1h→`60`, 4h→`240`, 1d→`D`, 1w→`W`. Checked against
    Bybit's v5 docs (message shape: `topic`, `data[]` with `start`, `open`, `high`, `low`, `close`,
    `volume`, `confirm`) and against live `/v5/market/kline` data: the `W` bar opens Monday 00:00 UTC,
    like ours, so 1w is streamed too. Acks and pongs have no kline topic and are ignored.
  - CME and Bitstamp stay on "Closed bars" (polled every minute).
    Reconnects back off from 1 s to 30 s with jitter; 30 s without a kline counts as a dead socket; a
    tab hidden for 60 s closes the socket and showing the tab reopens it; after any reconnect the recent
    bars are refetched. Trade streams were rejected (tens of messages a second on a phone).
- **Indicators are computed in the browser**, with the same TradingView definitions as
  `swellchart/indicators.py` (EMA/RMA seeded with the mean; RSI 50 on a flat market) and the same
  test vectors. They include the forming bar and cover only the loaded bars, so values near the
  oldest loaded bar are warm-up and shift when older pages load, as on TradingView. 50,000 bars cost
  about 11 ms (RSI and MACD).
- **Panes:** volume (bull or bear at half opacity), RSI(14) on a fixed 0–100 scale with dashed 70 and
  30 guides, MACD(12,26,9) as line, dashed signal and histogram. **Volume on, RSI and MACD off by
  default** (owner decision), saved in the browser. Heights are set by dragging the separators
  (price 3 : 1 each) and are not saved; the separators are not keyboard-operable, the toggles are.
- **New tokens `indicator` and `indicator-signal`**: neutral greys (owner decision), so indicator
  lines reuse no colour that already has a meaning (blue and orange are bull and bear in the
  colour-blind palette); the signal line is also dashed. Both reach 3:1 on the chart background.
- **Crosshair readout:** OHLC, change % from the previous close, volume, the RSI and MACD values when
  those panes are on, and "Spike" on a flagged bar (also drawn in the warning colour). Distances to
  the nearest invalidation, target and gap are measured from the crosshair's price when it is in the
  price pane, else from the current price (owner decision). The readout moves below the stale banner
  while it shows, so the banner never covers it and the chart itself never moves.
- **The current-price tag is the candle series' own last-value label**; the 300 ms flash is on the
  price in the legend. Other tags go through `PriceTagLayer`: Lightweight Charts' label alignment
  stacks overlapping tags around the current price, equal prices merge into one tag, and only as
  many as fit are shown, by priority (invalidation, nearest gap, targets, plan levels).
- **Times:** intraday bars are labelled in the browser's time zone (24 h); daily and weekly bars by
  their UTC date, so a bar keeps its own date everywhere.
- **Overlay layer** (`web/src/features/chart/overlays/README.md`): overlays are React children of the
  chart that attach series or pane primitives, register readout slots, price tags and summary
  sentences, and redraw only when their data changes.
- **Keyboard:** the chart is one tab stop; arrows read bars (announced politely), Shift+arrows
  scroll, + and − zoom, Home and End jump, Esc clears. A text summary describes the loaded bars.
- **Theme changes are noticed on `<html>`** (a MutationObserver on `class` and `data-palette`), not
  through the store, so the chart also follows Storybook's toolbar.
- **The API compresses responses over 1 kB** (gzip): a synthetic 5,000-bar 15m page drops from about
  815 kB to 117 kB.
- **Performance, measured** with `pnpm perf:chart` (Docker, headless Chromium, software rendering
  on a shared VPS, 1440×900, **the real clock**: Playwright's fake clock quantises animation frames
  to 16 ms and gave misleading medians earlier), 55,000 15m bars after a 5,000-bar prepend, default
  panes (volume) then all panes. Three runs, range shown (default / all panes):
  - **Pan and zoom** down to 0.5 px a bar, no ticks: median frame 16.7 ms in every run; p95
    33.4 ms in every run; frames over 25 ms 25 to 34% / 37 to 48% (the review saw 55% once with
    all panes); under 1 px a bar p95 33 ms too. Frame times fall on the 16.7 ms vsync grid, so the
    median is a cliff (16.7 or 33.3 ms) and is **not gated**; the gate is the share of frames
    over 25 ms (at most 80%) and the p95 (at most 50 ms), about 1.5 times the worst seen.
  - **A tick of the forming bar** (candles only): `setData` 2 ms; the frame that paints it 37 to
    46 ms on average (max 50 to 100 ms) with either pane set.
  - **A tick that pushes every series** (the first, and each new bar): `setData` 6 to 7 ms / 21 to
    22 ms; paint frame 71 to 83 ms on average (max 100) / 189 to 194 ms (max 200 to 233 ms).
  - **A stored bar replacing an older one**, not conflating (historical updates): `setData` 5 to
    8 ms / 19 to 21 ms, the next frame 68 to 89 ms / 184 to 210 ms. Conflating (reload):
    135 to 161 ms / 545 to 871 ms, the next frame 90 to 114 ms / 169 to 294 ms.
  - First full `setData` 140 to 167 ms / 445 to 507 ms; prepend (full resync) 203 to 208 ms /
    518 to 612 ms. Long tasks over a run 11 to 13 totalling 0.8 to 1.0 s / 1.6 to 2.3 s.
  - The tick frame is measured one frame late on purpose: the draw requested during `setData`
    runs at the start of the next frame, so the frame the tick runs in only measures `setData`
    (an earlier version of the bench missed this and showed ticks as nearly free).
- **What a tick costs, and why** (the review's profiles): after any `series.update()`, Lightweight
  Charts rebuilds that series' render items over **every loaded bar** (`_fillRawPoints`, the bar
  colorer, a binary search per item) and produces a lot of garbage. A tick therefore costs about
  loaded bars × series updated, whatever the zoom or the rasteriser: the paint after a tick is
  about 40 ms with only the candles updated and 190 ms with six series on 55,000 bars. Below 1 px
  conflation adds about 25 ms inside `update()` (the library rebuilds the conflation level). A
  visible-range cap or resampling would not help: the cost scales with loaded bars, not visible
  ones.
- **Tick throttle** (owner decision, a reversible default, `TAIL_THROTTLE_MS` in `controller.ts`):
  a tick of the forming bar updates only the candle series, which takes a tick from about six
  series rebuilt to one. Volume, RSI and MACD for the forming bar follow at most every 5 s
  (trailing, so the last tick always lands; timed with `performance.now()`, not the wall clock),
  and immediately when a bar closes (a new bar appears) or when any older bar changes. The
  incremental indicator state is always kept current, so values in the legend and readout never
  lag. Cost: the volume bar and indicator tail can be up to 5 s behind the candle. Even so a tick
  still costs one paint of about 40 ms and the pushes every 5 s cost up to about 190 ms with all
  panes; revisit it with a real phone measurement, or by keeping fewer bars in the indicator
  series.
- **Patching an older bar** (a stored bar replacing a streamed one, about once per bar close) uses
  `update(bar, true)` while the chart is not conflating (bar spacing at least 1/devicePixelRatio,
  which includes the default zoom) and reloads the affected series with `setData` while it is,
  because a historical update throws under conflation. More than 64 changed bars also reload.
  Only bars the series already has are updated historically: when the same sync also appends a
  bar (a poll arriving after the stream fell behind), the new bars follow as plain updates,
  because the library throws "Cannot update non-existing data point" for a historical update of
  an unknown time. Tests: a fake series that throws on both, and the real library in jsdom with a
  stub canvas; a story plus a Playwright check patch an older bar at 0.5 px spacing without error.
- **The price pane's top margin follows the pane's height**, not only the legend's: a pane
  primitive re-derives it whenever the pane is laid out (window resize, rotation, separator
  drags), and it stops when nothing changed so it cannot loop.
- **Route errors stay inside the shell:** the shell route has an `errorElement` (a designed error
  state with a reload button), so a screen that throws does not replace the whole app.
- **The market button and the legend show the venue** ("BTCUSDT · Binance spot", "BTCUSDT · Bybit
  perp"), because the same symbol is a different series on each.
- **The summary uses the browser time zone**, like the reading cursor (`describeBar`).
- **Home and End** move the reading cursor to the first and last loaded bar and announce it.
- **Readout slots are keyed by slot and owner**; the legend shows the nearest level across all
  providers of a slot; an unmounting overlay removes only its own provider.
- **`showCursorAt(time, {scroll})`** finds the bar containing the time (the last bar at or before
  it); it scrolls only when `scroll: true` (arrow keys), so overlays cannot move the view.
- **Older-bars chips sit clear of the TradingView logo**, and the price pane's top margin follows
  the legend's measured height (ResizeObserver), so the newest candles never sit under a taller
  legend. RSI and MACD scale margins keep the axis in 0 to 100 and the bottom label unclipped.
- **The 50,000-bar cap is exact:** the last older page asks for `min(4000, 50000 - loaded)` bars.
- **A stream opened in a hidden tab is paused like any hidden tab**, after the usual 60 s (the
  visibility handler runs once after it is registered).
- **Known limitation:** on intraday timeframes the axis day label (for example "23 Dec") appears
  at UTC midnight, because Lightweight Charts weights ticks by UTC dates while we format ticks in
  the browser's zone; for non-UTC users the label can sit a few hours off local midnight.
- **The chart stays lazy:** a unit test (`src/test/bundle.test.ts`) walks the static import graph from `main.tsx`
  (stopping at dynamic `import()`) and fails if it reaches Lightweight Charts, `features/chart` or
  the price streams; a synthetic graph test shows it reports the chain. Main bundle 282.13 kB gzipped before,
  283.78 kB after rebasing on the settings screen; chart chunk 53.6 kB → 69.2 kB.
- **Deviation from the plan's screenshot recipe:** the screenshot helper does not move the mouse to
  (0, 0): Playwright's mouse starts without hovering, and moving it there drew a crosshair.

## 2026-12-21 · Crypto market data (M1, #9)

- **Sources and history starts**, read from the public endpoints on 2026-12-21: Binance BTCUSDT
  spot 1m starts 2017-08-17 04:00 UTC; Bybit BTCUSDT linear 1m starts 2020-03-25 10:36 UTC,
  although the instrument's `launchTime` is 2020-03-15 (its first hours are thin, flat trading);
  Bitstamp BTCUSD daily starts 2011-08-18. Funding history is walked back until the exchange
  returns nothing. All of it uses public endpoints, no keys, through ccxt 4.5.98.
- **Closed bars come from REST polling, not WebSockets.** At hh:mm:05 each live feed asks for the
  bars since its newest stored bar, minus `data.live_overlap_minutes` (2), and keeps those whose
  minute has ended. Bars must be final and validated; ccxt's `watch_ohlcv` does not pass on the
  exchanges' "closed" flags; a WebSocket needs an asyncio loop and reconnection beside the
  synchronous scheduler; a missed message would be a silent hole while a poll with overlap asks
  again; five seconds of delay do not matter for 15m and higher analysis. Live prices for the chart
  (#14) and alerts (#26) can still use WebSockets. Sub-minute needs in the worker would change this.
- **The overlap re-stores recent minutes, but only changed ones.** A re-fetched minute with the same
  prices and volume as the stored one is dropped before ingest: otherwise every overlap minute would
  mark an already closed bucket "revised" each minute and re-run the pipeline for nothing (#12's
  swing detection recomputes in full on every dispatch). A feed with no bars yet starts one hour
  back and logs that the backfill should run.
- **Pagination.** Binance and Bybit return the first `limit` bars at or after `since` and skip gaps,
  so the next page starts after the last bar. Bitstamp returns a fixed window of `limit` x bar
  length (ccxt sets `end` that way), so the next page starts at the window's end, even after an
  empty window. Every venue gets 1000 bars per request, its maximum. A page that makes no progress
  stops the run with an error.
- **Rate limits.** ccxt's built-in limiter spaces requests (50 ms Binance, 20 ms Bybit, 75 ms
  Bitstamp), within the venues' public limits. Backfills retry transient errors (timeouts, 429,
  5xx, region blocks) 5 times with 2-16 s backoff. Live jobs do not retry: the next run comes
  within a minute.
- **The backfill** (`swellchart-data backfill`) works one UTC week of 1m bars per step, or 52 weeks
  of daily bars. Each step stores the bars without resampling, re-fetches missing minutes once,
  rebuilds the week's higher bars and those of any instrument whose spike flags the peer check
  changed, and then records progress in `backfill_progress`. A re-run resumes at the recorded end;
  `--restart` fetches again. Progress never shrinks and every write is an upsert, so an interrupted
  run adds no duplicates.
- **The full 1m history goes into Postgres until #11 archives it**: about 4.9 million Binance rows
  and 3.6 million Bybit rows, roughly 1-1.5 GB, an estimated 1-2 hours. Re-running an old-range
  backfill after #11 re-inserts old 1m bars, and #11's job archives them again.
- **Bitstamp is backfill-only.** The wave series uses it only before Binance's first day, so no live
  job polls it.
- **Bar-close dispatch.** The worker runs `pipeline.run_bar_close` for every closed 15m-1w bar of a
  watched instrument: one lane (job) per instrument; bars in time order, lower timeframe first;
  each run `data.dispatch_settle_seconds` (10 s) after it is submitted, so the other venue's same
  minute and its spike recheck are stored before analysis reads the bars.
  - **Once per close, again for a revision.** What a feed submits comes from every ingest result:
    `changes[tf].closed`, `changes[tf].revised` (late minutes, spike flags that flipped, holes
    filled by the re-fetch, `reflagged`), and the same for each `rechecked` peer and each ingest
    `repair_holes` returns. Closed and revised bars are dispatched, with `as_of` the bar's end;
    unchanged bars never are (swing detection, #12, replays from a checkpoint on a revision).
  - **A revision is never folded into a newer bar.** Per instrument and timeframe a lane keeps the
    newest pending close and, separately, the oldest pending revision of an older bucket. The
    revision runs first with its own `as_of`, then the close: a step that works incrementally from
    the last `as_of` (swings) would otherwise never see the changed bar. Of several waiting
    revisions only the oldest runs, since a step rebuilds from there on. Only closes collapse into
    the newest.
  - **Restarts and failed runs.** The `as_of` of every successful run is stored per instrument and
    timeframe (`dispatch_watermark.as_of`), and so is the oldest revision that has not run yet
    (`revised_from`, set when a revision is queued, cleared when it ran). A `catch_up` job runs at
    start and every 5 minutes: per timeframe it queues the newest closed bar newer than the
    watermark (a fresh table queues the newest of each once) and the pending revision. A bar whose
    run failed is not queued again before a backoff of 1, 5, 15 and then every 60 minutes, and is
    never given up while it is still the newest bar that did not run: a database blip that
    outlasts one attempt (or the catch-up itself) loses nothing. If loading the settings or
    instruments fails, the due bars go back on the queue. Closes missed while down collapse into
    the newest one per timeframe, as in an outage; a failing lane is logged and does not stop the
    catch-up of the others.
  - **A burst of revisions ends at the newest `as_of`.** When a revision ran as of an older bucket
    than the timeframe's newest run and no newer close is pending, the newest bucket is queued
    again right after it, so steps that rebuild up to the revision's `as_of` are brought back to
    the present.
  - **Failures.** A failing run is logged and the next bar runs normally; the failed one is retried
    under the backoff above.
- **No overlapping runs.** Every job has `max_instances=1` and `coalesce=True`, and a lane refuses to
  run twice at once. The worker must stay at one replica (README, Railway services): the dispatcher's
  queue and the health lock live in memory.
- **Stale detection.** Feeds record a bar only when it is newer than the last one, so re-stored
  overlap minutes never revive a stale feed. The check runs at hh:mm:40 under the same lock as the
  feeds' records.
- **Holes.** Every 10 minutes each live feed re-fetches once the missing minutes of the last 72 hours
  (`data.hole_check_hours`) through `repair_holes`; the backfill does the same for each week it
  stores; `swellchart-data repair` covers older ranges (only 1m hole-check sources; it refuses others): it also rebuilds the 15m-1w bars of each week in which it stored bars and of
  the peers whose spike flags changed, because the ingest skips buckets older than the 1m retention
  (90 days). It dispatches nothing to the pipeline, so analysis of old revisions waits for the
  next close or a backtest.
- **Funding.** Settlements go into `funding_rate`: backfilled from the listing, then the newest 200
  every hour. The current rate, mark and index price and next settlement go into `perp_quote` every
  minute, and only the latest is kept: v1 stores no mark-price history, and backtests use the 1m
  bars and the funding history. Storing mark-price bars would change this, if the backtester ever
  needs them.
- **Risk tiers.** Bybit's `GET /v5/market/risk-limit` is read at start and daily at 00:10 UTC, checked
  with the sizing engine's rules (limits rise, rates never fall, leverage never rises), and stored
  only when changed. Invalid tiers are logged and ignored. Tier 1's empty `mmDeduction` is stored
  as 0.
- **Sizing reads the stored data.** `get_perp_spec` uses the stored tiers and Bybit's funding interval
  when they exist, #7's table otherwise. `/sizing` uses the stored current funding rate when the
  request has none and the rate is at most 15 minutes old; otherwise it still assumes the baseline
  and warns.
- **Binance's base URL is configurable** (`BINANCE_API_URL`, for example
  `https://data-api.binance.vision`, Binance's market-data-only host), because api.binance.com
  refuses some regions with HTTP 451. Bybit is reported to refuse US addresses. **Run the Railway
  worker in a European region** (owner action) and check with `swellchart-data check` after
  deploying.
- **ccxt sits behind `ExchangeClient`.** Only the worker and `swellchart-data` import it (it loads
  every exchange and takes a second or more). Each venue has one client per process with a lock,
  because a ccxt object is not thread-safe. Tests use fakes.
- **The worker now needs `DATABASE_URL`.** Before #9 it only pinged its heartbeat.
- **Owner questions settled with the defaults.** Run the first full backfill once per environment.
  Only the latest mark price is stored (no 1m mark-price bars).

## 2026-12-21 · Settings screen (UI·2, #13)

- **No separate mockup** (decided by the orchestrator): the screen is designed from the spec, the
  tokens and shadcn/ui, and reviewed in Storybook and on the pull request's Vercel preview.
- **Sections are sub-routes**, `/settings/:section`: account, risk, filters, fees, alerts,
  display, instruments, telegram, and for admins analysis, watched and members. Desktop and tablet
  show a section list beside the section (`/settings` opens Account); a phone shows the list at
  `/settings` and one section per page with a back link. A trader never sees the admin sections;
  their URLs and unknown ones go back to `/settings`. Traders do not see the shared analysis
  settings, as the spec says, although the API lets every member read them.
- **Forms are plain React state driven by one field table per section** (`personalFields.ts`,
  `analysisFields.ts`), not react-hook-form and zod: the table holds labels, units, help and the
  bounds of `settings.py`, and the API's 422 stays the authority. A test fails when a setting has
  no field in the table, and a backend test keeps `web/src/test/settings-defaults.json` equal to
  the code's defaults, so adding a setting means adding its field. To regenerate the JSON after a
  setting changes, from `backend/`:
  `uv run python -c "import json; from swellchart.settings import AnalysisSettings, UserSettings; print(json.dumps({'user': UserSettings().model_dump(mode='json'), 'analysis': AnalysisSettings().model_dump(mode='json')}, indent=2))" > ../web/src/test/settings-defaults.json`
  then `corepack pnpm prettier --write src/test/settings-defaults.json` in `web/`.
- **Each section saves with an explicit Save** and sends only the fields that changed. Nothing is
  shown as saved before the server accepts it. A refetch (for example after a Realtime reconnect)
  never overwrites an unsaved edit, and leaving a section with unsaved changes asks first.
- **Units:** shares are stored as fractions and shown as percentages (risk, margin budget, fees,
  slippage, gap thresholds); confidences stay decimals from 0 to 1, because they are rankings, not
  probabilities. Conversions round to 12 significant digits. Inputs accept a comma as the decimal
  separator (phone keypads in many locales); grouping commas are read only in Account equity and in
  whole-number fields (`25,000`, `1,000`), see below. Lists are separated by commas or spaces and
  use a full stop for decimals.
- **Defaults come from the API:** `GET /settings/defaults` and `GET /analysis-settings/defaults`
  return the code's defaults. Reset puts the default value back with PUT; a value equal to its
  default is not stored, so the field follows the code again.
- **A comma is a decimal point in every decimal field except Account equity**, where it may group
  thousands (`25,000`, never a group after a leading zero). Whole-number fields have no decimal part,
  so there `1,000` is 1000 while `1,5` and `0,055` are refused as not whole. Spaces inside a number
  are ignored only where grouping is read (`25 000`); in a decimal field `0 055` is refused. Reading `0,055` as 55 would turn a 0.055% fee into
  55%, so grouping is opt-in per field (`grouping` in the field table).
- **A refused save moves you to the problem:** the Analysis tabs are controlled, a blocked or
  refused save selects the first tab with an error and focuses that field, and an alert says what to
  fix ("Fix 1 field on Waves"). A field disabled by its switch (`enabledWhen`) is not checked and
  its edit is not sent.
- **The plan instrument and the BTC wave series must be watched instruments:** `PUT
/analysis-settings` refuses (422, at `data.plan_instrument` or `data.wave_series_btc`) a key that
  is not watched, and the UI offers only watched instruments for those two fields (all instruments
  for `data.wave_series_btc_history`). Together with the 409 on unwatching, the two can never
  disagree.
- **Live-feed and data-quality settings apply when the worker restarts:** the worker reads the
  analysis settings once at start, so those two groups say so. Reloading them live can be a later
  issue.
- **Dialogs that return a one-time password ignore closing while the request runs** (Escape, outside
  click, Cancel, the close button), because closing would discard a password the server has
  already created.
- **Dict-valued settings merge key by key**, so a key can never be removed through PUT. The UI
  edits the values of existing keys only (sensitivity, price scale, FVG age, spike peers), and
  `waves.guideline_weights` is read-only (set by calibration, M7).
- **UI-only checks** where the backend accepts any string: sensitivity thresholds (`10%` or
  `2.5atr`), `data.backfill_start` (a date), instrument keys in lists (known instruments).
- **The 2% cap:** the risk cap cannot exceed 2% and risk per trade cannot exceed the cap; both are
  checked before saving, and the API checks again.
- **Time zones:** the picker lists the browser's IANA zones plus UTC, with each zone's current
  offset, and can take this device's zone. The API's tzdata list decides what is valid. Quiet hours
  off is `null`; switched on they start at 23:00-07:00; they span midnight when the start is later
  than the end, and equal times are refused.
- **Followed instruments:** `GET /watchlist` and `PUT /watchlist` with `{"instruments": [keys]}`.
  PUT replaces the user's set among the watched instruments; an unknown or unwatched key is a 422
  `{"code": "not_watched", "message"}` and nothing changes. Each switch saves at once, one at a
  time.
- **Decided by the owner: a new member follows no instruments**, and Settings tells them they get
  no plans or alerts until they pick some (a notice on Followed instruments). Reversible: seeding
  default follows at invite time would be a small change in `users.invite`.
- **Watched instruments:** `GET /admin/instruments` lists every instrument with `watched` and
  `required_by`; `PUT /admin/instruments/{key}` with `{"watched": bool}` changes it (404 for an
  unknown key). An instrument the analysis settings name (`data.wave_series_btc`,
  `data.plan_instrument`) cannot be unwatched (409) until that setting changes. Unwatching asks
  first. No event is written; members see the change at their next instruments refresh, and the
  worker when it next reads the instruments (#9, #10).
- **Decided by the owner: unwatching keeps who follows it.** The `user_watchlist` rows stay,
  hidden (every read filters on `instrument.watched`), and come back if the instrument is watched
  again, so an admin's shared change never deletes personal choices.
- **Members in Settings:** invite (email, name, role), reset sign-in and remove, each confirmed.
  The one-time password is shown once in a dialog that closes only with Done, with a Copy button;
  it is never kept in the query or mutation cache. Admins, including yourself, have no actions:
  they are reset or removed with `swellchart-admin`.
- **Decided by the owner: an admin may invite another admin** from Settings (the API allows it),
  with a warning ("Admins can only be reset or removed from the command line"); Trader is
  preselected.
- **The Account section states the spec's two limits** (the owner can see the database; a reset
  gives the admin a working password), as Users and access asks.
- **Telegram** is a placeholder until #26; the Bybit connection (#35-#37) will be one more section.
- **Theme and palette stay settings of this device** (Display > This device); `show_minor_gaps`
  is saved to the account.
- **Postgres repository tests** are now every `tests/test_*_pg.py` file, in CI and the README.

## 2026-12-21 · App shell (UI·1, #8)

- **No separate mockup for the shell** (decided by the orchestrator). It is designed straight from the
  spec's principles, visual language and layout. The owner reviews it in Storybook (theme and palette in
  the toolbar) and on the pull request's Vercel preview; the stories stand in for the mockups the UX
  quality bar asks for.
- **Layout per breakpoint**, decided in one place (`web/src/app/layout.ts`) at Tailwind's `md` (768 px)
  and `xl` (1280 px):
  - Desktop: a header with the screen tabs; a narrow docked left rail with the watchlist, timeframes and
    overlay toggles; the chart; an inspector on the right and a bottom drawer with Gaps and Plans, both
    laid over the chart; the copilot drawer.
  - Tablet: an icon rail for the screens, and one side panel (Watchlist or Details) that slides over the
    chart.
  - Phone: full-width content, a bottom tab bar, and details and the market picker in draggable bottom
    sheets. A phone turned to landscape (landscape, at most 500 px high, touch screen) hides every bar
    and shows the chart; turning it back returns to the screen it came from.
- **Decided by the owner: on desktop the inspector and the bottom drawer slide over the chart**, as the
  spec's first design principle says, instead of docking and shrinking it. Only the left rail is docked,
  and it is narrow. The chart keeps its full size underneath, and the panels are closed by default: they
  open when the user opens them (header buttons "Inspector" and "Gaps and plans") or selects something,
  never on a live update (principle 5). The drawer has no strip when closed, so it does not cover the
  chart's time axis. A panel covers the newest bars at the chart's right edge while it is open; closing
  it is one click.
- **Decided by the owner: timeframe keys follow the spec's order:** 1 = 15m, 2 = 1h, 3 = 4h, 4 = 1d,
  5 = 1w, and every picker lists them in that order. Digits also match by physical key (AZERTY), and
  [ and ] also work when typed with AltGr, as on Hungarian or German keyboards. Shortcuts are ignored
  while typing in a field.
- **Decided by the owner: number format** is grouping with commas and a full stop for decimals
  (104,250.50) for everyone until a display setting exists, and 24-hour times in the browser's time
  zone. Prices show as many decimals as the tick size has.
- **UI state** (`web/src/stores/ui.ts`, Zustand): instrument, timeframe, overlay toggles, the selection
  (one scenario, plan or gap), the ranked scenario ids that [ and ] step through (set by the scenario
  screens), and the panels. Saved in the browser: theme, palette, instrument, timeframe, overlays
  and the drawer (not the inspector: it opens with a selection, which is not saved). A selection opens
  only the details surface of the current layout (inspector, side panel or phone sheet), and closing
  one closes the others, so resizing never brings the same details back elsewhere. Changing the
  instrument clears the selection; changing the timeframe clears a
  selected scenario.
- **Default instrument:** `BTCUSDT@binance-spot`, the wave series (`wave_series_btc`), so the chart and
  the scenarios agree; otherwise the first watched instrument.
- **Instruments come from `GET /instruments`** (built in M1·1, #6), with their types in
  `web/src/lib/market.ts`: the watched instruments in id order, each with its feed status and last bar
  time. The watchlist shows them in that order and marks a stale feed with a word and an icon. Until the
  endpoint exists the watchlist shows its error state.
- **Live events.** One Realtime channel per signed-in member, on inserts into `event`; row-level security
  decides which rows arrive. Each event refreshes the queries under its type's root keys: scenario →
  `scenarios` and `analysis`; gap → `gaps` and `analysis`; plan → `plans`; alert → `alerts`; health →
  `instruments`. Refreshes are batched for 250 ms, so a burst of bar-close events refetches once. Every
  query key starts with a root from `web/src/lib/queryKeys.ts`; a query outside them never refreshes
  live.
- **Feed status has one source: the instruments list.** It arrives with `GET /instruments` when the page
  opens (`feed_status`, `last_bar_close`); a `health` event (`{ kind: "feed", instrument, status: "live" |
"stale", last_bar_close, since }`) patches the cached list at once and the list is then refetched. The
  banner and the watchlist read only that list. The browser reads `event` only through Realtime, as the
  spec says.
- **Reconnects.** supabase-js rejoins the channel by itself. When it does, the app refetches every
  active query except `/me` (refetching `/me` could swap the app for an error card if the API blinked).
  Events that happened while disconnected are not shown in the tray; their data is refetched. When the
  browser comes back online or the tab becomes visible, a channel that is not live is opened again. On
  the first connection the instruments list is refetched once, so a feed that went stale between the
  first read and the subscription still shows.
- **Event payloads:** besides the health payload above, any event may carry an optional one-line
  `payload.summary` for the notification tray; without it the tray shows the event type and the
  instrument. Event types the app does not know are ignored.
- **Focus returns to what opened a surface.** Sheets, the palette and the copilot open from state, not
  from a Radix trigger, so the app remembers the opener and focuses it again on close; the inspector,
  side panel and drawer move focus to their header button. The timeframe picker is a radio group with
  arrow keys. Shortcuts match the typed key first, so `[` typed with AltGr on AZERTY still cycles; the
  physical-digit fallback (AZERTY digits) ignores AltGr and the numpad.
- **Notification tray:** the events received in this session (at most 50), newest first, with an unread
  count on the bell; no toasts or pop-ups. Choosing a scenario, plan or gap event selects it.
- **Signing in as someone else clears more than the query cache:** the tray and the selection are
  cleared too, so a shared browser never shows the previous user's plan or alert events.
- **Stale-data banner:** laid over the top of the chart, so it never pushes the chart down. It names each
  stale feed and the time of its last bar, and also shows when live updates have been disconnected for
  10 seconds.
- **Retries:** queries retry network errors and 502, 503 or 504 up to twice. Other API errors (401, 403,
  404, 500, 501) show the error state at once, with a Try again button.
- **Bottom sheets** use Radix Dialog with Motion's drag (both already in the stack), not vaul. The
  handle is also a button, so a sheet can be resized from the keyboard.
- **The PWA is hand-written:** `public/manifest.webmanifest`, PNG icons made from the favicon by
  `web/scripts/make-icons.mjs`, and `public/sw.js`. No `vite-plugin-pwa`: it brings Workbox, and its
  support for Vite 8 is unconfirmed. The service worker caches only the hashed build files under
  `/assets/` and the HTML shell (network first, used only offline). It never handles another origin (the
  API, Supabase, exchanges), a request other than GET, or any other path, so no user's data is ever
  stored and nothing can leak between users. It is registered only in production builds, and Vercel
  serves `sw.js` with `Cache-Control: no-cache`. To retire it, deploy a `sw.js` that unregisters itself.
- **Theme colour:** the manifest and `<meta name="theme-color">` use hex copies of the `--background`
  token (`web/src/pwa/themeColor.ts`); a unit test checks they still match the token.
- **Screenshot tests take Storybook stories, not the running app.** The static Storybook build needs no
  API, Supabase or sign-in; stories seed the query cache and the stores. The shell's stories use
  stand-in screens, so its baselines change only when the shell changes; each screen adds its own
  screenshots. The clock is fixed, so times such as "no new bar since 13:58" never change.
- **Baselines are made in the image CI uses:** `mcr.microsoft.com/playwright:v1.66.1-noble`, where the
  version is `@playwright/test` in `web/package.json`, pinned exactly (a unit test checks `ci.yml` names
  the same tag). `pnpm visual:update` builds Storybook and writes baselines inside that image with
  Docker; CI's `visual` job runs in the same image and never writes them. Always `--workers=2` (memory
  on the dev machine). Snapshot names have no platform suffix because they are only ever made in that
  image. With rootless Docker the script runs as the container's root, which is the host user.
- **Supersedes** the M0 entry that deferred Playwright and the PWA manifest.

## 2026-12-21 · Sizing engine (M6·1, #7)

- **Bybit BTCUSDT facts, as of 2026-12-21** (public V5 API: `GET /v5/market/instruments-info` and
  `GET /v5/market/risk-limit`, `category=linear&symbol=BTCUSDT`): leverage from 1× to 150× in steps
  of 0.01; lot size and minimum order 0.001 BTC; minimum order value 5 USDT; tick 0.10; funding
  every 8 hours. They live in `swellchart/planner/exchange.py` as `BYBIT_BTCUSDT_PERP`.
- **Default risk-limit tiers.** All 35 tiers as Bybit listed them that day (tier 1: up to 300,000
  USDT, maintenance margin 0.33%, 150×; tier 2: up to 2,000,000 USDT, 0.5%, 100×). This is the
  fallback until #9 stores live tiers. A position uses the first tier whose limit is at least its
  value. Sizing requires the maintenance margin rate never to fall and the max leverage never to
  rise from one tier to the next, as in Bybit's table.
- **Liquidation ignores Bybit's maintenance-margin deduction.** The spec's formula uses the rate
  only. Above 300,000 USDT, Bybit subtracts a deduction, so the formula puts liquidation slightly
  closer to entry than Bybit does, and the safety check errs on the safe side. The deduction is
  stored with each tier for later. The exchange's own figure replaces this in M9.
- **Cost per unit** c = fee × entry + (fee + slippage) × stop. The entry fee is charged at the entry
  price, the exit fee at the stop, and slippage once, on the stop's market exit. Risk in USD
  includes c, so with no limit binding it equals equity × risk before rounding.
- **Sizes round down to the 0.001 BTC lot**, so rounding never raises risk. A plan below Bybit's
  minimum order (0.001 BTC or 5 USDT) is refused rather than rounded up. Leverage is then the
  notional divided by the margin budget, rounded up to 0.01, at least 1×.
- **The leverage cap is the lower of the user's max leverage and the tier's max leverage.**
- **The spec's "lower leverage step by step, then shrink the size" is computed in closed form**: the
  highest leverage on the 0.01 grid that keeps liquidation at least the safety multiple × the stop
  distance away (and within the caps), then the largest size whose margin fits the budget at that
  leverage. It gives the same result as stepping, and is checked by property tests.
- **When even 1× fails the safety rule**, sizing refuses (HTTP 422) instead of proposing a plan. At
  the defaults that is a long stop more than about 49.8% below entry.
- **Reported limits:** `max_leverage`, `liquidation_safety`, `exchange_max_leverage`,
  `exchange_risk_limit`. Any of them adds a `risk_reduced` warning that gives the lower risk.
  Rounding to the lot size is not reported.
- **Funding estimate** = position value at entry × rate × holding hours ÷ 8. It is positive when the
  position pays and negative when it receives, and it counts part of an interval as a fraction of
  one. When no rate is given, it assumes Bybit's baseline of 0.01% per 8 hours (the interest-rate
  part of funding) and warns `funding_rate_assumed`, until #9 provides the current rate.
- **Stop buffer:** the spec's "0.1% of price" is taken of the invalidation price. With a tick size,
  the stop rounds outward (down for a long, up for a short), so the buffer never shrinks.
- **`POST /sizing`** reads the signed-in user's risk settings and accepts optional overrides named
  as in the settings (`equity_usd`, `risk_per_trade`, `max_leverage`, `fee_per_side`, `slippage`),
  plus `funding_rate` and `holding_hours`. The overrides pass the same validation as the settings
  (risk at most the user's cap, the cap at most 2%) and are never saved. The margin budget and the
  safety multiple come only from settings. Equity comes from the request, else from the user's
  `account_equity_usd`, else the call is refused. Only the plan instrument (Bybit BTCUSDT
  perpetual) is sized. Its spec comes through the dependency `get_perp_spec`, which #9 replaces.
- **Shares are fractions** in the API (`risk_pct` 0.01 means 1%), as in the settings.
- **A portfolio-guard helper** (`portfolio_guard`, warning when summed risk exceeds the user's 5%)
  is added for #25, which wires it to armed plans.
- **Validation errors no longer echo the rejected value.** FastAPI's default 422 body repeats each
  rejected input as JSON, which raised a 500 for `Infinity` or `NaN` (found by the `/sizing` tests).
  A handler in `create_app` drops `input`, `ctx` and `url` from request validation errors, and the
  errors built from settings validation (`PUT /settings`, the `/sizing` overrides) leave out `input`
  too, since it held the user's whole risk section.
- **Settings refuse Infinity and NaN** (`allow_inf_nan=False` on every settings section), so a
  saved value can never break later calls. `max_leverage` is at most 1000 in the settings and in
  `/sizing` (Bybit's highest is 150×); the engine also clamps a larger cap before it counts steps.
- **Request bounds on `/sizing`:** `funding_rate` must be within ± the contract's funding limit
  per interval (`PerpSpec.max_funding_rate`, Bybit BTCUSDT 0.333%); `holding_hours` at most 8,760
  (one year).
- **Refusals are `{"code", "message"}`.** A sizing refusal is HTTP 422 with `detail` set to
  `{"code": <SizingErrorCode>, "message": ...}`; a missing equity uses code `no_equity`. Field
  validation errors keep FastAPI's list form. The web type is `SizingRefusal`.

## 2026-12-21 · Data core (M1, #6)

- **Instruments and keys.** Keys follow `symbol@venue-kind`. The nine v1 instruments are loaded by
  migration `20261222000100`.
  - Crypto sources, all fetched from the public endpoints on 2026-12-21:
    - Binance `exchangeInfo`: BTCUSDT tick 0.01, step 0.00001.
    - Bybit `v5/market/instruments-info` (linear): BTCUSDT tick 0.10, qty step 0.001, launched
      2020-03-15.
    - Bitstamp `trading-pairs-info`: btcusd `counter_decimals` 2, so tick 0.01.
    - Multiplier 1 for all three.
  - CME tick sizes and contract units, from CME's published contract specifications:

    | Contract | Tick                 | Contract unit (multiplier) |
    | -------- | -------------------- | -------------------------- |
    | BTC      | $5 per bitcoin       | 5                          |
    | MBT      | $5 per bitcoin       | 0.1                        |
    | ES       | 0.25 index points    | 50                         |
    | NQ       | 0.25 index points    | 20                         |
    | GC       | $0.10 per troy ounce | 100                        |
    | CL       | $0.01 per barrel     | 1,000                      |

    cmegroup.com refused scripted requests (HTTP 403), so recheck these against Databento's
    `definition` records (`min_price_increment`, unit of measure) in #10.

  - CME continuous series are keyed `<root>@cme-continuous`: BTC, MBT, ES, NQ, GC, CL. The roll
    rule (a calendar front month, matching TradingView's BTC1!) is #10's choice.
  - `watched` is false for Bitstamp (history for the wave series) and MBT (fill-in only).
  - `session_profile_id` stays null until #15.
- **Indicators follow TradingView's Pine definitions**, so values match what traders compare against:
  - ATR = RMA of true range, with TR₀ = h−l and the first value at bar 13.
  - RSI uses RMA of gains and losses, with the first value at bar 14; a flat market gives 50.
  - MACD's EMAs are seeded with the simple mean (MACD from bar 25, signal from bar 33).
  - TA-Lib's ATR starts one bar later; pandas' `ewm` seeds with the first value.
  - The recursions are plain Python loops (about 20 ms per 100k bars); Numba only after profiling.
- **Validation rules beyond the spec:**
  - non-finite values and negative volume are rejected
  - `ts_open` must sit on its timeframe's grid
  - bars that have not closed yet (more than 5 s of clock tolerance) are rejected
  - duplicates keep the last row

  Rejected bars are logged, never stored, so they become holes and get the one re-fetch.

- **Spike rule.** "Range" is h − l of the bar. The comparison is with ATR(14) of the same 1m series
  up to the previous bar, and spike bars never update that ATR, so one bad print cannot hide the
  next.
  - **Confirmation.** A peer venue's bar in the same minute confirms the spike when its relative
    range ((h−l) / midpoint) is at least `spike_confirm_ratio` (50%) of the bar's.
  - **Missing peer minute.** When a peer has no bar for that minute, the bar cannot be checked and
    is not flagged. This covers peer outages and Binance before Bybit listed the perpetual
    (Aug 2017 to Mar 2020). Adding a Bitstamp 1m peer for that period is an open owner question;
    the default accepts the gap.
  - **No peers.** Instruments with no peer (ES, NQ, GC, CL, Bitstamp) are never flagged: without a
    second venue, a news minute looks exactly like a bad print, and flagging it would hide real
    fills. A micro contract (MES, MNQ, MGC, MCL) could become a peer later; another open owner
    question.
  - **Settings.** Peers are a shared setting (`data.spike_peers`).
  - **Recheck.** When a peer's minute arrives later, the dependent instrument's flags are rechecked
    and its higher bars revised, so the result does not depend on arrival order.
- **Spikes in higher timeframes.** A spike 1m bar adds volume but no prices to 15m and higher bars,
  so spikes never create pivots or FVGs there. A bucket made only of spikes keeps them and is
  flagged.
- **Rolls inside a bucket.** Each contract's run of minutes becomes its own bar. The first keeps the
  bucket start; a later one starts at its contract's first minute. This keeps
  `(instrument_id, tf, ts_open)` unique and never mixes contracts.
- **When a higher bar closes.** By data, not wall clock: when its last minute arrives, or with the
  next bar if that minute is missing. Late bars report the bucket as revised. Feeds must send
  closed bars only.
- **Holes.**
  - One row per missing minute (`candle_hole`), only for `data.hole_check_instruments` (Binance
    spot and Bybit perp; CME has quiet minutes).
  - Only between received bars, only during trading hours.
  - Re-fetched once, ever; a row is deleted when its bar arrives. Minutes are recorded only when a
    re-fetch was actually attempted, so a repair run without a re-fetch hook does not use up the
    one try.
- **Stale feeds.**
  - Each feed declares its cadence: 1 minute for exchange feeds, 15 minutes for CME polling.
  - A feed is stale when the trading time since its last bar's close exceeds
    `data.stale_after_bars` (2) × cadence.
  - It recovers only when bars arrive.
  - Hours come from `trading_hours_for`: crypto spot and perpetuals are 24/7; CME instruments have
    no checks until #15 links their session profiles.
- **`health` event payload:** `{"kind": "feed", "instrument", "status": "live" | "stale",
"last_bar_close", "since"}`, with `ref_id` the instrument key and `user_id` null.
- **`/instruments` also returns `feed_status` and `last_bar_close`**, so the stale banner has a
  state at page load.
- **`/candles` semantics.** `start` is inclusive and `end` exclusive. The response holds the latest
  `limit` bars (default 1000, max 5000), oldest first, with `has_more`. Datetimes must carry a time
  zone. Unwatched instruments can be read too.
- **The pipeline's `data` step:**
  - It loads the latest 5000 closed bars (`data.analysis_lookback_bars`).
  - For the BTC wave series on 1d and 1w, Bitstamp history goes before Binance's first bar.
  - Binance's first, partial bar is replaced by Bitstamp's bar for that bucket.
- **Storage mechanics:**
  - Bulk upsert copies into a temporary table, then inserts with `on conflict`.
  - Each ingest takes per-instrument advisory locks, in id order.
  - Incremental resampling never rebuilds a bucket older than the 1m retention
    (`data.one_minute_days_in_postgres`), so archived months are safe.
- **Repository integration tests** run only when `SWELLCHART_TEST_DATABASE_URL` is set, so the
  backend job skips them; CI's database job runs them against the local Supabase stack and fails
  if any is skipped. The README shows the command.
- **Review fixes.**
  - The `data` step bounds every read by `as_of` (no look-ahead) and splices Bitstamp history only
    when the Binance window is shorter than the lookback.
  - A spike recheck re-flags the dependent from the first new peer minute to its newest bar,
    because a flipped flag changes the ATR of every later bar; flags are the same in any arrival
    order.
  - Late bars of an instrument itself (a repaired hole, a catch-up page, history backfilled after
    live bars) re-flag the stored bars after them, and a peer recheck re-flags only its own
    minutes; both read further forward only while flags flip, up to 200 bars (the Wilder weight
    limit) past the last flip. Flipped minutes are reported (`IngestResult.reflagged`,
    `PeerUpdate.minutes`) and their higher bars rebuilt as revised.
  - A stale feed becomes live only when the bar brings it within the stale threshold, so catch-up
    pages do not flap stale/live/stale.
  - `repair_holes` returns the ingests its re-fetches caused, so their closed and revised bars
    reach the pipeline.
- **The `data/` ignore rule is anchored** (`/data/`, `/backend/data/`): the bare pattern also
  ignored the `swellchart.data` package.

## 2026-12-21 · Users and access

- **Decided by the owner:** the owner will invite a trader friend to test Swellchart, so users must be
  able to work independently. Separation is built now, before M1, and the analysis is shared:
  candles, gaps, swings, wave counts and the analysis settings exist once, while risk settings,
  plans, journal, alerts, the Telegram link, copilot chats and the Bybit key belong to one user.
  The spec has a new section, Users and access.
- **Why now:** the per-user tables are still empty, so adding `user_id` is a schema change. After M6
  it would be a data migration.
- **A new migration, not an edit of the M0 one.** `20261221120000_users.sql` replaces
  `private.app_owner` with `private.app_user` (role admin or trader) and copies any owner row in as
  an admin, so a database that already ran M0 upgrades without losing its owner. The `user_id`
  columns are `not null` without a default: if a table ever holds rows when this runs, the migration
  fails instead of guessing whose they are.
- **Invitations by one-time password, not by email.** Supabase's built-in email only reaches the
  project's own team, and an SMTP provider is one more account to run. An admin creates the account
  (`swellchart-admin invite`, or `POST /admin/users`), sees a 24-character random password once and
  passes it on privately. The API refuses everything but `/me` and the call that confirms the new
  password until the user has chosen their own (`must_change_password`), and Realtime sends them
  nothing. TOTP comes first, because the API requires a TOTP-verified session even for `/me`.
  - Weakness: whoever uses the one-time password first enrolls the authenticator. Pass it privately,
    have it used promptly, and reset the sign-in if in doubt.
- **The API checks the password really changed** (from review). `private.app_user` keeps a sha256
  digest of `auth.users.encrypted_password` from the moment the one-time password was set, and
  `POST /me/password-changed` unlocks the account only when the current hash differs. Without it,
  a client could skip the step, and an attacker holding a pre-reset access token could undo a
  reset. It relies on Supabase refusing to set the same password again (`same_password`). It would
  also unlock if Supabase rewrote the stored hash at sign-in, which it does only when an operator
  changes the hashing cost or key between the invite and the first sign-in.
- **Sessions are checked, not just tokens** (from the second review). A signed access token stays
  valid until it expires (an hour), even after a reset or sign-out deletes its session. The API
  and `private.is_member()` (Realtime) both call `private.session_active`, which requires the
  token's `session_id` to exist in `auth.sessions`, so a token stolen before a reset never works
  again, even after the member unlocks the account with a new session. It costs one indexed lookup
  per request.
- **The membership SQL lives in the migration** as `private.add_member`,
  `private.confirm_password_changed` and `private.require_password_change`, so the pgTAP tests
  exercise the statements the API runs. A check constraint makes a member waiting for a new
  password always have a digest; without one, any password would unlock the account.
- **Reset, added beyond the ask.** Without it, a member who lost their phone could only be removed,
  which deletes their data. `reset` sets a new one-time password and deletes every TOTP factor
  through Supabase's admin API. Supabase signs out every session when an admin sets a password.
- **Admins only from the command line** (from review). A reset hands the admin a password that
  would let them sign in as that member, so through the API an admin can reset or remove traders
  only, never themselves or another admin. `swellchart-admin` can do both: it needs the production
  environment, which only the owner has, and it is how a locked-out admin recovers.
- **`swellchart-admin`** (`backend/src/swellchart/admin_cli.py`) is how the first admin is created and
  how members are managed until the Members part of Settings is built (M6). It needs `DATABASE_URL`,
  `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`, the same variables as the API.
- **Two roles only**, admin and trader. An admin manages members, the watched instruments and the
  shared analysis settings.
- **Settings are two models with no key in common.** `AnalysisSettings` (swings, waves, gaps, data,
  copilot) lives in the renamed `analysis_settings` table and only an admin changes it, through
  `PUT /analysis-settings`. `UserSettings` (risk, alerts, display) lives in `user_settings`, one row
  per user, through `PUT /settings`. Moved to make the split clean: `gaps.show_minor_gaps` became
  `display.show_minor_gaps`, `gaps.alert_minor_gaps` became `alerts.minor_gaps`, and the daily brief
  switch and time are now per-user alert settings.
- **Defaults invented here:** copilot messages per user per day: 100 (one shared value, counted per
  user). Minimum password length stays 12 (from `supabase/config.jsonc`). One-time passwords are
  24 characters with every character class, so they pass any `password_requirements`.
- **Alert times and time zones are validated** now that each user sets their own: `HH:MM` and an
  IANA zone name. `tzdata` is a dependency because the slim container image has no zone files.
- **Upgrading a database with saved settings:** the migration moves the `risk` and `alerts`
  sections and the moved keys out of the old shared row into the first admin's `user_settings`.
  Alert values saved before validation existed (time zone, quiet hours, brief time) are dropped if
  invalid, because one stored invalid value would make every later read and change of the user's
  settings fail.
- **SQL tests** (`supabase/tests/users_test.sql`, pgTAP, run in CI with `supabase test db`) check
  Realtime visibility per user and per session, the grants, the journal's composite key, the
  membership functions and the removal cascade through plans and journal.
- **The command line removes orphaned sign-in accounts.** `swellchart-admin remove` deletes a
  Supabase user even without a membership, for example one a failed invite left behind.
- **Events:** `event.user_id` is null for shared events. Plan and alert events must have a user, and
  Realtime shows a member only shared events and their own.
- **Followed instruments:** `instrument.watched` (admin) says what is analysed; `user_watchlist` says
  which of those each user gets plans and alerts for.
- **Telegram:** `TELEGRAM_CHAT_ID` is gone. One bot serves everyone, and each user links their own
  chat with a one-time code (`/start <code>`), built in M6.
- **Bybit keys are per user and sealed.** This replaces "only the worker holds the key" below. The API
  holds a public key (`BYBIT_KEY_SEAL_PUBLIC_KEY`) and seals each pasted key with it (libsodium sealed
  box); only the worker holds the private key (`BYBIT_KEY_SEAL_PRIVATE_KEY`). Nobody can read a key
  back through the app.
- **The web app clears its query cache when the signed-in user changes**, so a shared browser never
  shows the previous user's data.
- **What the owner can see:** no app feature shows an admin another user's personal data, but the
  owner operates the database, and a reset gives the admin a working password for that member
  (the member notices: they are signed out and their password stops working). Tell invited users
  so.

## 2026-12-21 · Bybit account integration

- **Decided by the owner:** Bybit is the trading exchange. After v1, Swellchart syncs the Bybit
  account read-only (equity, positions, executions, fee tier). It still never places orders, so the
  spec's "suggest and alert only" decision is unchanged. The spec has a new section, Bybit account
  sync, and a new milestone, M9, after v1.
- **Only the worker holds the key.** (Superseded by Users and access: keys are per user and sealed,
  and the worker holds only `BYBIT_KEY_SEAL_PRIVATE_KEY`.) This first reserved the names
  `BYBIT_API_KEY` and `BYBIT_API_SECRET` for the worker's Railway variables. No key variable is in
  `env.py` or `.env.example` yet: they arrive with M9, so nothing reads a key before the read-only
  check exists.
- **Skeleton changes now:** a `swellchart.account` module slot, and the setting
  `risk.equity_source`. Its only value is `manual` until M9 adds `bybit`, so the API cannot accept
  a source it cannot honour.
- **No tables yet.** The tables in the spec (`exchange_account`, `account_snapshot`, `position`,
  `execution`) and the `account` event type come as an M9 migration, so the schema holds nothing
  unused until then.
- **Decided by the owner:** the sync reads the owner's main Bybit account, which trades in isolated
  margin mode, matching the plans. If the account's margin mode is ever not isolated, the app warns
  and alerts instead of comparing liquidation prices. Since it is the main account, its equity may
  include holdings not meant for trading, so the equity source stays the owner's choice in
  Settings, and the Bybit figure is shown beside the manual one. The withdraw-permission check
  matters most here: a key on the main account is the one that could move funds.
- **Consequences of the main account** (from review):
  - IP binding is required, not optional, so M9 needs a static outbound IP on Railway.
  - The sync reads linear positions, orders and fills for every symbol. Only positions on a plan's
    instrument get plan warnings, journal matching and the default stop alert; all positions count
    in the portfolio guard.
  - The sync checks that the account is a unified trading account (`unifiedMarginStatus` 3 to 6),
    which the spec now assumes rather than lists as decided.
  - In isolated mode Bybit's account-wide wallet fields don't apply, so available balance and margin
    in use are stored per coin; equity still comes from `totalEquity`.
  - A position with auto-add margin on can lose more than its margin; without a stop the guard
    treats it as unlimited risk.
- **Design impact for the M0 mockups:** Settings needs space for the account connection (status,
  key checks, expiry, equity source), the chart for an open position's entry and liquidation
  lines, and the plan card for position warnings. These can be shown as later states in the
  mockups.

## 2026-12-21 · M0 skeleton

### Repository and tooling

- **One repository, three parts.** `backend/` is the Python package for the API, worker and engines;
  `web/` is the React app; `supabase/` is the Supabase CLI project with the migrations. Vercel builds
  `web/`, and Railway builds `backend/` once and runs it as two services (three since #28; live since
  December 2026, see the [runbook](runbook.md)).
- **Package managers: uv and pnpm.** uv pins Python 3.12 (the spec's version) and locks the
  dependencies; pnpm is pinned through `packageManager` in `web/package.json`.
- **Linters.** Python: ruff (format and lint) and mypy in strict mode. Web: oxlint (the default in the
  Vite template, and much faster than ESLint), Prettier, and TypeScript 7.
- **CI** runs on GitHub Actions with three jobs: backend, web, and database. The database job applies
  every migration to a fresh Postgres, then lints the `public` and `private` schemas. Extensions are
  left out because pg_partman's own functions produce false errors.
- **Railway's settings live in Railway, not in the repository** (2026-12-22). Each service's root
  directory, start command, schedule, health check and restart policy are set by hand in its
  settings; the README's "Railway services" table is the record. The `railway.*.json` files were
  removed: Railway's config as code is deprecated, new services cannot use it and existing files
  stop being read on 2027-01-01. Railway's replacement (`.railway/railway.ts`) is not used yet.
  Vercel uses `web/vercel.json` with root directory `web`.

### Settings

- **Defaults live only in code** (`backend/src/swellchart/settings.py`). The `settings` table (now
  `analysis_settings` and `user_settings`, see Users and access) stores just the overrides, and `PUT /settings` saves only the values that differ from the defaults.
  As a result, a default nobody touched follows the code when the backtester retunes it.
- **Settings the spec implies but does not give a value for**, with the defaults chosen here:
  - FVG age limit before hiding: 500 bars on 15m and 1h, 300 on 4h, 200 on 1d.
  - Alert time zone: UTC, until each user sets theirs. Quiet hours are off.
  - Opposing-scenario confidence limit: 0.5 (from the plan filters).
  - Portfolio risk warning: 5% (from Portfolio guard).
  - Seed match tolerance: 0.5%.
  - Copilot model: `claude-opus-5-5`.
  - Daily brief: off, at 08:00 once it is switched on.
- **`risk_per_trade_cap` cannot be set above 2%.** The spec calls 2% a hard cap, so the model rejects
  any higher value, not just a higher risk per trade.

### Database

- **Enumerations are text columns with check constraints**, not Postgres enum types, so adding a
  value is a one-line migration. They match `swellchart/domain.py`.
- **Prices are `double precision`.** Analysis does not need exact decimals, and floats are faster.
  Revisit this if the journal ever has to reconcile exact fills.
- **Session schedules are three tables.** The spec lists `session_profile` with its break windows.
  It is split into `session_profile` (one row per schedule), `session_window` (dated weekly breaks,
  one row each) and `session_holiday` (dated exceptions). This keeps "store windows as dated config"
  in plain rows instead of JSON.
- **Candles.** The primary key is `(instrument_id, tf, ts_open)`, and `contract_symbol` records which
  contract a continuous bar came from. Each contract of a future can also be its own `instrument`.
  An extra timeframe, `1d_session`, holds CME's session-aligned daily bars.
  - Partitions are monthly, managed by pg_partman, and start at 2011-08-01 so that Bitstamp's daily
    history has a place.
  - pg_cron runs `partman.run_maintenance_proc()` every hour to keep three months of partitions
    ready ahead of time.
  - Each partition holds every timeframe, so the 90-day limit on 1m bars has to be a delete job in M1.
    It cannot be a partition drop.
- **Fields added to the spec's tables:**
  - `gap`: `max_excursion` (the spec asks for it under Fill tracking), `hidden` (for old FVGs),
    `session_break_id`, and `created_at`. Direction and zone may be null only on seed rows.
  - `pivot`: `sensitivity` (coarse, medium, fine) plus the `threshold` it ran with. A provisional
    extreme has `confirmed_at` null.
  - `trade_plan`: points at the exact snapshot it came from (`scenario_id`, `scenario_as_of`), and
    adds `counter_trend`, `funding_estimate_usd` and `warnings`.
  - `alert`: a `dedupe_key`, for the 30-minute dedupe window.
- **Scenario snapshots** have the primary key `(id, as_of)`. The `scenario_latest` view returns the
  newest snapshot of each scenario.
- **Plan statuses** are proposed, armed, taken, dismissed, expired and closed. The spec uses "armed"
  and "taken" but gives no full list.
- **Reference data is not loaded yet.** Instruments, session windows and the seed gaps arrive in M1
  and M2, once tick sizes and CME hours are checked against the venues (spec: Domain facts 2). The
  seed list is already in `backend/src/swellchart/gaps/seed.py`.

### Access and authentication

Superseded in part by Users and access, above: members in `private.app_user` replace the single owner.

- **Row-level security is on for every table, and only one policy exists: the owner may read
  `event`, with a TOTP-verified (`aal2`) session.** That policy is what Supabase Realtime needs. The Data API exposes nothing else
  (`auto_expose_new_tables` is off and all privileges are revoked). The API and worker connect
  directly to Postgres and bypass RLS.
- **The owner** is one row in `private.app_owner`, checked by `private.is_owner()`. The API reads the
  same user id from `OWNER_USER_ID`. Supabase sign-ups are off.
- **API tokens.** The API accepts tokens signed with Supabase's asymmetric keys (ES256, RS256 or
  EdDSA, fetched from the project's JWKS endpoint), and HS256 only when a legacy secret is
  configured. It checks the audience and issuer, the owner's user id, and that the session is
  TOTP-verified (`aal2`). Turning `REQUIRE_MFA` off skips only that last check.
- **First sign-in enrolls TOTP.** If the owner has no authenticator yet, the sign-in screen enrolls
  one, so no separate setup step is needed.
- **Endpoints that are not built yet answer 501**, naming the milestone that delivers them. They
  still require sign-in. `/settings` and `/health` work now.

### Web app

- **Router:** React Router, with every screen loaded on demand (the spec names no router).
- **shadcn/ui:** the `radix-nova` preset on Radix primitives, which brings in shadcn's `cn` package.
  The spec's `accent` token (selection, focus, primary actions) is shadcn's `--primary` and `--ring`;
  shadcn's own `--accent` is the quiet hover surface.
- **Theme and palette:** the `.dark` class on `<html>` (dark is the default) and
  `data-palette="colorblind"`. Both are saved in local storage.
- **Draft tokens.** The colour values are drafts, to be approved with the M0 mockups. A unit test
  checks WCAG AA contrast (4.5:1) for every text colour on every surface, in both themes and both
  palettes.
- **Type scale:** Tailwind's text sizes are replaced by the spec's five: `text-xs` 12 px, `text-sm`
  14 px, `text-base` 16 px, `text-lg` 20 px, `text-xl` 28 px.
- **Chart colours.** Lightweight Charts needs plain colours, so the chart converts the oklch tokens
  by painting one pixel on a canvas. It re-reads them when the theme or palette changes.
- **Storybook 11** with the docs and accessibility add-ons, and theme and palette switches in its
  toolbar.
- **Deferred:** Playwright screenshot tests and the PWA manifest come with the first real screens
  (M2 and M3). Until then there is nothing worth taking screenshots of. (Superseded by App shell, above.)
- **Bundle size.** The main bundle is about 200 kB gzipped (Supabase client, React, Radix). Split it
  further before checking the spec's Lighthouse target.
