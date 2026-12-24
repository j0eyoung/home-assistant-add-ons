# Changelog

## 0.7.0 - Only You Can Reach It

### 🌟 Features
* **The terminal now answers Home Assistant and nobody else.** Until now the add-on trusted every caller: any other add-on could read your account, orders and journal, place paper orders, cancel live ones and use your Claude sign-in, and so could any device on your network once the direct port was opened. Now only the page in the Home Assistant sidebar gets in. Nothing changes if that is how you open it.
* **The direct port needs a key.** New `access_key` option on the Configuration tab (at least 16 characters). With it set, open `http://<address>:8501/?key=<key>` once in a browser and that browser stays signed in for 30 days; a program sends `Authorization: Bearer <key>`. Left empty, the direct port answers nobody.

### 🔧 Improvements
* **`max_order_value` checks against the terminal's own quote.** It used to take the price the page sent, which could belong to the symbol you were looking at a moment earlier. A buy limit is still valued at its own price; every other order is valued at the higher of the quote and its own price. A market order for shares with no quote available is refused while the limit is on. Option orders are valued as before.
* An order with a side, order type or time in force the terminal doesn't offer is refused, and so is a quantity or price that isn't a real number.

### 🐞 Fixes
* **The classic screens are reachable through Home Assistant only.** With `ui: classic` the direct port and other add-ons used to reach them with no login. The direct port does not serve the classic screens any more, with or without a key.

## 0.6.3 - Claude Opus 5.6

### 🔧 Improvements
* **With an Anthropic API key, the research desk now uses Claude Opus 5.6** for questions, the morning brief, headline sentiment and alert explanations. Opus 5.6 needs an API account with Anthropic's standard 30-day data retention.
* **With your Claude subscription, it follows Claude Code's own default model.** Claude Code inside the add-on is now 2.1.354, where that default is a 5.6 model on most plans.

## 0.6.2 - Names Never Cut Off

### 🔧 Improvements
* **Full company names on the movers cards.** On the classic screens (`ui: classic`), a long company name on a Daily movers card used to end in "…". It now wraps onto the next line.
* **The Terminal name at the top is never cut off.** In a narrow window the name next to the logo used to be clipped; it now moves under the logo instead.

## 0.6.1 - Safer Orders and Cleaner Errors

### 🌟 Features
* **Hard limits per order.** Two new options on the Configuration tab: `max_order_value` (dollars) and `max_order_shares` (shares, or option contracts). An order over either limit is refused before anything is sent, on the web terminal and the classic screens, and the order review warns you first. Option contracts count as 100 shares of value. Selling shares you hold, or buying back a short you hold, is never stopped, so a limit can't trap you in a position. Both start at 0, which means no limit.

### 🔧 Improvements
* Long words and links in messages, key figures, panel titles and headlines now wrap on a phone instead of running off the screen.
* Links from news and company data open only as web addresses.

### 🐞 Fixes
* **The classic screens now ask for the trade PIN too.** With `ui: classic`, orders were sent without the trade PIN, even in live mode. They now ask for it exactly like the web terminal (and let you create one with your first live order), and `reset_trade_pin` works there as well.
* **A live IB Gateway login always asks for the PIN.** If the IB Gateway the terminal connects to is logged in to a live account while the add-on is set to paper (for example `ibkr_port` set to the live port), the order review now says so in red, marks it LIVE and asks for your trade PIN.
* **Orders never switch accounts on their own.** If the account you picked on the ticket isn't connected when you review or submit, the order now stops with a message instead of going to your other broker.
* **API keys stay out of error messages.** A failed request to Finnhub, Financial Modeling Prep or FRED could show its key in an error on the page, in the add-on log or in an answer to the AI. Errors now hide it.
* **The AI's filing reader only reads sec.gov.** It now accepts only secure sec.gov links, including after redirects.
* **The AI's account tools keep one broker connection.** Asking the AI about your portfolio or orders a second time could fail for Interactive Brokers, because each question opened a new connection. A failed connection attempt also no longer leaves a background task running.
* **Realized gains with fractional shares.** Selling fractional shares could leave a tiny leftover lot that later showed up as an extra closed trade with almost no profit, throwing off the trade count and win rate.
* Removing a price alert can no longer remove or duplicate the wrong alert.
* Collected data in a folder (`store_type: folder`) can only be read from and written to inside that folder.

## 0.6.0 - A New Look: Your Desk as an Annual Report

### 🌟 Features
* **A complete redesign.** The black-and-orange terminal is replaced by a bright, easier-to-read desk styled like an annual report: white statement sheets on a light page, a dark side bar, and one cobalt highlights panel. The text is larger and there's more room between figures.
* **Five sections instead of 33 codes.** Everything now lives in Desk (portfolio, trade, journal, gains, alerts), Stock, Markets, Research (Ask AI, morning brief) and Settings. On a computer the open section lists its screens with plain names; on a phone the five sections are the bottom bar and the screens are tabs at the top. The codes still work: type `NVDA GP`, `PORT` or `WEI` in the search box, and each screen shows its code beside its name.
* **Today, reconciled.** The Portfolio opens with your equity, today's change and open P/L in large figures, and explains today's change line by line: last close, moves on your holdings, closed trades, cash and fees, then equity now under a double line (Alpaca accounts).
* **Statements.** Positions read like a statement: losses in brackets, and a total row under a double line. Totals redraw their double line when the figures change.
* **Your own marks in violet.** What you paid and your waiting price alerts are drawn as violet lines on a stock's charts, and alerts are noted beside your holdings, so your levels never get mixed up with market data. Watching a stock also shows in violet.
* **Clearer company facts.** Key facts are grouped (company, valuation, results, balance sheet, shares and dividends, price and analysts) with plain names such as Price / sales and EV / EBITDA.

### 🔧 Improvements
* Chart legends show a colour sample for each line, and price labels make room for the last-price tag.
* The stock header shows only the figures that exist (a closed market has no day range yet) and adds the 52-week range.
* LIVE mode is marked across the page: a red line under the top bar and a red edge on the highlights panel, as well as the LIVE badge.
* Proper icons replace the text symbols on buttons, and loading screens show a progress line.

### 🐞 Fixes
* Company margins, growth and ownership showed as tiny percentages (0.75% instead of 75%) in Key facts.

## 0.5.0 - Market Clock, a Ticket That Knows Your Position

### 🌟 Features
* **Market clock in the top bar.** Next to PAPER/LIVE a badge says whether the market is in pre-market, open, after hours or closed, and counts down to the next open or close ("OPEN · closes in 2h 14m", "CLOSED · opens Mon 9:30 AM ET"). It knows market holidays and early closes from Alpaca's calendar. Its dot is green when prices arrive live, amber when they're refreshed every few seconds, and grey while the market is closed. On a phone it shows just the state.
* **The order ticket shows what you already hold.** Under the symbol: how many shares you hold, your average cost and open P/L, a **Sell all** (or **Buy to cover**) button that fills in the quantity, and your buying power.
* **Warnings before you review an order.** The ticket warns straight away if a sell is more than you hold (and would open a short position), if you don't hold the stock at all, or if a buy costs more than your buying power. The same warnings appear again in the review box.
* **Today's change from your account.** The Portfolio's "Today" tile now shows your account's change since the last close, in dollars and percent, so trades you closed today count too (Alpaca). Open P/L also shows the percent on what you paid.

### 🔧 Improvements
* The ticket shows the bid and ask while the market trades, and the estimate uses the price you'd likely get (the ask for a buy, the bid for a sell).
* Renaming, creating and removing watchlists, writing a trade review and removing a journal entry now use the app's own dialog box instead of the browser's pop-up, which the Home Assistant app doesn't always show. Delete is greyed out when you have only one watchlist.
* Profit and loss figures carry a + or - sign as well as their colour.
* Nothing is cut off any more: long company names, menu names (such as "Gains & dividends"), idea and prediction labels wrap instead of ending in "…", and chart price labels like $100,000 fit.
* On a phone: the small buttons (move up/down, remove, cancel) are bigger to tap, the Positions table drops the Avg cost and Value columns to fit, and the command box hint is shorter.
* Easier to read and use with a keyboard: dim grey text has more contrast, there's a visible outline on whatever has keyboard focus, and flashing prices and animations stop when your device asks for reduced motion.
* Help explains the market clock, and no longer says settings are kept per browser.

### 🐞 Fixes
* On a phone the Watchlists table headings sat one column to the left of their numbers.
* The Day P/L and Open P/L figures on the Portfolio showed in small grey text instead of large green or red.

## 0.4.0 - 2026-10-19
- **Trade PIN.** Live orders ask for a 4 to 8 digit PIN before they're sent, even when you're already signed in to Home Assistant. You create it with your first live order, or under My trading plan, where you can change it, turn it off, or ask for it on paper orders too. Five wrong tries lock orders for 15 minutes. Forgot it? Turn on `reset_trade_pin`, restart the add-on, then turn it off again.
- **Settings shared across devices.** Chart ranges, indicators, recent tickers, the last screen and the other saved choices are now kept by the add-on, so your phone and PC match (they were stored separately in each browser).
- **Bracket and trailing stops.** Take profit and stop loss go in with the order on Alpaca and now Interactive Brokers (the other cancels when one fills). New "trailing stop" order type, and a "trailing stop once filled" option on a buy: the add-on watches the entry and places a trailing stop for the shares that filled, even with no page open. They're listed under Orders.
- **Journal stats.** Win rate, average win and loss, profit factor, average result per trade and in multiples of your planned risk (R), broken down by setup tag, with an equity curve for each setup.
- Tab icon: the browser tab and phone home-screen icon now use the add-on's icon.
- Fixed: switching between Income, Balance sheet and Cash flow on Financials gave an error, and the app didn't reopen on the last screen you used.

## 0.3.0 - 2026-10-14
- **Opens straight away.** The page no longer waits for the broker connection and the AI check (which could take a minute after a restart). Screens that need the broker say "Connecting to your broker…" and fill in by themselves.
- **Live prices.** Prices on screen are pushed from the server once a second from the Alpaca stream (every 5 seconds for indexes, futures and anything the stream doesn't cover), instead of the page asking every 5 seconds.
- **Size by risk** on the order ticket: enter the dollars you're willing to lose and a stop price, and it sets the share count, capped by the max position size in My trading plan, and fills in the stop loss. The risk amount starts from your plan's risk per trade.
- **Portfolio vs the S&P 500**: the equity chart shows what the same money would have done in SPY over the same range, with how far ahead or behind you are. New panels for open P/L by position and closed P/L by journal tag.
- **Alerts explain themselves**: when a price alert hits, the AI adds a two-sentence "why" from the latest headlines, earnings dates and the market's move. It shows as a second notification and on the Alerts screen.
- **Keyboard shortcuts**: `/` command bar, `[` `]` step through recent tickers, `D` `G` `N` `F` `A` `E` `O` for the stock screens, `B`/`S` buy or sell ticket, `P` portfolio, `W` watchlists, `M` markets, `I` Ask AI, `?` for the list. The command bar lists your recent tickers when empty, and the side column shows them too.
- Each screen remembers its settings (ranges, statement, screen, idea list, prediction topic, backtest) and the app reopens on the last screen you used.
- Notifications can be closed by clicking them; old ones no longer replay when the page reloads.
- New smoke test (`python -m tests.smoke`) that checks every API route, the order safety checks and the page scripts before a release.

## 0.2.0 - 2026-10-07
- **New terminal interface.** The slow Streamlit screens are replaced by a fast Bloomberg-style web app: function rail, command bar (type `NVDA GP`, `AAPL N`, `PORT`), dense panels and a live watchlist column. Every previous screen carries over, and prices update every few seconds.
- **Phone friendly.** On a phone or the Home Assistant app it shows one panel at a time with bottom tabs (Home, Stock, Market, Trade, AI).
- Faster: slow data is cached and refreshed in the background, the main screens are pre-loaded at start-up, and watchlist quotes come in one batch from Alpaca. Price alerts and earnings reminders are checked on the server even when no page is open.
- Charts are drawn in the page itself (line, candles, SMA, Bollinger, RSI, MACD, volume, compare with SPY).
- Option `ui`: `new` (default) or `classic` to go back to the previous screens if anything is missing.

## 0.1.16 - 2026-10-03
- Fixed: Ask AI could sit forever without replying when using your Claude subscription. It now sends a small summary of the screen (Claude looks up the rest with its tools) instead of first gathering every data set, which could take a minute or more. Prediction-market odds no longer hold up screens while they load.
- While Claude works, Ask AI shows what it's looking up ("Looking up: get_quote ..."). If something goes wrong you get the reason within seconds, and a stuck answer is stopped after 10 minutes instead of hanging.
- If your Claude sign-in has expired, Ask AI says so and Assistant > Connect Claude asks you to sign in again.
- Each question writes `[claude] ...` lines to the Log tab (started, tools used, answered or the error) to help track down problems.

## 0.1.15 - 2026-10-02
- **Claude now has 30 read-only research tools** when it answers through your subscription (Ask AI and the morning brief). It looks up what each question needs, for any asset class: quotes and history for stocks, ETFs, indexes, futures, forex and crypto; technicals; company profiles; 15 years of SEC financial statements; earnings; analyst views; valuation scores; news; insider trades; full SEC filing text; options chains with implied volatility, expected move and put/call ratios; ETF holdings and sector weights; a market overview (indexes, futures, yields, dollar, commodities, sectors); an S&P 500 screener; any FRED economic series (searchable); prediction-market odds; backtests; and your own portfolio, orders, journal, gains and trading plan. None of the tools can trade.
- The tools run as an always-on service inside the add-on, so they're ready instantly.
- Effort: Ask AI and the morning brief run at **high**; headline sentiment at **low** (a quick rating that runs often in the background).
- Gemini and an Anthropic API key still get the on-screen data bundle rather than the tools.

## 0.1.14 - 2026-10-02
- Faster switch to the Assistant tab: the morning brief is now written in the background (about a minute) instead of holding up the page; it appears when ready, and the rest of the app stays usable meanwhile.
- The "are you signed in to Claude" check (which starts a small program, slow on the Green) is reused for 10 minutes instead of 1.

## 0.1.13 - 2026-10-02
- Data collection now writes to the Log tab when it starts (`[collector] storage: ...`, saying whether collection is on and, if not, which setting is missing) and whenever it can't reach your storage. Before, a refused connection was silent.
- The Data collection screen says exactly why collection is off.
- Note: the collector starts the first time the app is opened after the add-on starts.

## 0.1.12 - 2026-10-02
- Fixed: uploads to Backblaze B2 (and other S3-compatible storage) could be refused because the storage library added checksum headers those services don't accept.
- New **Test connection** button on Assistant > Data collection: saves and reads back a tiny file and shows the exact error if the storage refuses.

## 0.1.11 - 2026-10-02
- **Data collection** (Assistant > Data collection): after each market close, saves daily price history for the S&P 500 and your stocks (back to 1980 where available), minute prices, daily statistics snapshots, SEC financial statements (weekly) and news with sentiment to **your own storage**: an S3-compatible bucket (Cloudflare R2, Backblaze B2, or a NAS) or a network folder. Nothing is stored on the Green. Off until you set `store_type` and its settings on the Configuration tab.
- Charts and backtests read daily prices from your collection first (instant, and long history no longer depends on Yahoo). A split or dividend that re-adjusts past prices is detected and that stock's history is rebuilt.
- New settings: `store_type`, `store_path`, `s3_endpoint`, `s3_bucket`, `s3_access_key`, `s3_secret_key`, `s3_prefix`, `s3_region`, `minute_backfill_days`.
- This update installs two new libraries, so it takes longer to build than the last few.

## 0.1.10 - 2026-10-02
- **Financials** now come from companies' own SEC filings: about 15 years of annual results (Yahoo had 4) and 12 quarters, with a chart of the headline lines (revenue and net income, assets and liabilities, operating and free cash flow). Yahoo is still used for companies that don't file with the SEC.
- **Backtest** has a new "Max" period that tests a rule on a stock's entire price history (back to 1980 for Apple), so it's tested through the 2000 and 2008 crashes too.

## 0.1.9 - 2026-10-02
Data from official free APIs instead of Yahoo, with Yahoo kept as a backup:
- Price charts, mini charts and the S&P 500 scan now come from Alpaca's market data (your existing keys). The S&P 500 scan takes about 10 seconds instead of about a minute. Today's chart adds the last 15 minutes from the live feed, since the free full-market data runs 15 minutes behind. The "MAX" chart range still uses Yahoo (Alpaca goes back about 10 years).
- News comes from Alpaca's feed (Benzinga) first.
- Company profile, key statistics and analyst ratings come from Finnhub first, so a stock you haven't opened before shows its numbers in about a second; Yahoo's fuller profile (the description, employees, price targets) fills in from the background.
- New "Research elsewhere" links on every stock page: Stock Analysis, Seeking Alpha, Google Finance, Finviz, TradingView, plus Koyfin and TIKR.

## 0.1.8 - 2026-10-02
Faster clicks:
- Live sections redraw less often, so clicks don't queue behind them: price header every 3 s (was 1 s), watchlist every 5 s (was 2 s), market panel every 15 s (was 5 s), alerts every 30 s.
- Watchlist quotes, mini charts and the earnings-reminder dates show the last saved copy instantly and refresh in the background, instead of making a page wait while they reload.
- Speed log: anything taking over a second is written to this add-on's Log tab as `[speed] ... took N s`, to pin down what's slow.

## 0.1.7 - 2026-10-02
- Fixed: the section bar (Home, Stock, Market, Assistant) and screen buttons at the top were invisible in 0.1.6, so you couldn't move between screens.

## 0.1.6 - 2026-10-02
Faster screens:
- Clicking a stock in a watchlist, the market panel, your positions or the S&P 500 movers opens it in place instead of reloading the whole app.
- A new stock's quote, company info, news, chart and analyst data now load at the same time instead of one after another.
- Headline sentiment is worked out in the background: the news shows straight away and the tags appear a few seconds later.
- Account balances and positions are reused for 10 seconds instead of being fetched again on every click (refreshed right after you place an order).
- If IB Gateway is down, screens no longer wait up to 8 seconds per click for it; the app retries every 30 seconds.

## 0.1.5 - 2026-10-02
- **Connect Claude** (Assistant): sign in with your Claude subscription the same way the Claude Code CLI does. Ask AI, the morning brief and headline sentiment then run on your subscription. New `ai_choice` setting (auto = subscription, then Anthropic API key, then Gemini).
- **My trading plan** (Assistant): goals, risk limits and rules, sent with every AI question along with your track record and recent journal notes.
- **Journal** (Home): every order you send is logged with your note and tags; add a review afterwards; win rate and profit/loss by setup tag.
- **Gains & dividends** (Home): realized gains (oldest shares first, short- vs long-term), dividends received and upcoming, CSV downloads.
- **Saved watchlists**: several named lists; add, remove and reorder them, or use "+ Watchlist" on any stock.
- **Size by risk** on the order card: shares worked out from how much you'll risk and your stop.
- **Headline sentiment**: each headline tagged Positive / Negative / Neutral, with an overall mood.
- **ForecastEx odds** on Predictions, read through IB Gateway (product codes set on that screen; FF to start).
- IBKR orders: the app waits a few seconds for IBKR to accept an order and shows IBKR's reason when it holds or rejects one.
- Claude Code is now installed in the add-on (first update takes longer).

## 0.1.4 - 2026-10-02
- Portfolio is the home screen; new **Home** section (Portfolio, Trade, Alerts). Clicking the logo goes home.
- Burnt-orange accent colour; gains stay green and losses are a true red.
- Order statuses in plain English ("Sending to IBKR", "Working", "Filled"...); the order list refreshes every 3 seconds; orders still being sent can be canceled.

## 0.1.3 - 2026-10-02
- The Interactive Brokers port now follows `trading_mode` when `ibkr_port` is left empty (4004 paper, 4003 live).

## 0.1.2 - 2026-10-02
- Default IB Gateway host corrected to `e8950327-ib-gateway` (add-ons installed from GitHub aren't named `local-...`).

## 0.1.1 - 2026-10-02
- Fixed the build failing with "pip: not found" (Home Assistant was swapping in its own base image).

## 0.1.0 - 2026-10-02
- First release as a Home Assistant add-on.
