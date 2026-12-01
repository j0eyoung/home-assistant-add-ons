# Budget

Home Assistant add-on: personal budgeting with SimpleFIN bank sync and Claude Code AI (categorization, questions, monthly reviews). Runs on a Home Assistant Green.

## Install

Add the repository `https://github.com/j0eyoung/home-assistant-add-ons` (Settings → Add-ons → Add-on Store → ⋮ → Repositories), install **Budget**, start it and turn on **Show in sidebar**. Then open Budget → Accounts:

- paste a setup token from [bridge.simplefin.org](https://bridge.simplefin.org) and click Connect;
- click **Connect Claude**, open the link, approve, paste the code back;
- add a manual account for anything SimpleFIN can't reach (e.g. a mortgage servicer);
- optionally, fill in older history with **Import from your bank** (below).

Coming from an older Budget install (the separate `budget` repo): the database doesn't carry over by itself. Copy the old add-on's newest `budget-YYYY-MM-DD.db` from `/addon_configs/<old id>_budget/backups` into this add-on's `backups` folder, then restore it from Accounts → Backups. Reconnect SimpleFIN and Claude.

## What it does

- **Safe to spend this week** (beside the month on the dashboard): the plan's monthly spending limit minus your regular bills (mortgage, utilities, insurance, subscriptions) and this month's set-aside for yearly bills, as a weekly amount, with what's left this week and per day. Bills and loan payments don't count against it; gas, groceries and other day-to-day spending do.
- **Until payday** (beside the month on the dashboard): where your checking account goes between today and the next paycheck. It takes off the regular bills charged to that account, card and loan payments due before payday (from their due dates), money set aside for yearly bills, and everyday spending at the account's pace over the last 60 days, and shows the lowest point and the day. The panel turns orange, and Needs attention says so, when that dips below the amount you want to keep there ($200 unless you change it in the panel's Settings, where you can also pick the account). Payday comes from your paycheck in Plan, or from your paychecks when there's no plan.
- **Dashboard**: the month on one green sign, styled after a highway guide sign: what's left overall and in each budgeted category, closest to running out first, with a marker for how far through the month you are; over-budget categories turn yellow, and spending with no budget is listed separately. Beside it: safe to spend this week, until payday, charges to check, today's check ("anything to flag?") and the payoff plan. Below: the month in figures (income, pre-tax savings, net worth, owed to you, tracked categories), cash flow and net worth.
- **Transactions**: AI categories, merchant rules, notes, and splits (one Costco trip into groceries + pharmacy). **receipt** takes a photo of the receipt; Claude groups the items by category and the split editor opens prefilled for you to confirm. The photo isn't stored. Tick several transactions to move them to a category at once.
- **To review** (Transactions tab, with a count on the tab and the dashboard): charges from the last 60 days whose category is the AI's guess. Mark each as right, or change it; a change offers to become a rule for that merchant ("Always put Starbucks in Dining?"), with a count of the other charges it would move. Claude sees your past choices when it categorizes new charges.
- **Paid back later** (Transactions → Owed to you): put a charge someone will pay back (work travel, a shared bill) in the **Reimbursable** category, or tap **paid back later** on it. It stops counting as spending and stays on the Owed to you list until it's paid back. When the money arrives, **Match a deposit** picks the deposit (same-amount ones first) and the charges it covers, and shows any difference; the deposit goes in Reimbursable too, so it isn't counted as income. **Paid back another way** covers cash or an app the bank doesn't show. Paid-back charges stay listed for 90 days with Undo. The AI never picks Reimbursable.
- **Budget**: monthly targets, 3-month averages, one-click fill from averages. **Roll over** on a category carries what's left at the end of the month into the next one, and overspending comes off it (counted from the month you turn it on; changing the target later doesn't change earlier months). The dashboard and the Budget tab show what was carried in. **Add category** takes a name and what it counts as (spending, income, pre-tax savings or a transfer); then **Sort past charges** has Claude pick the stores whose unconfirmed charges belong in it and moves them (they stay AI guesses, so recent ones land in To review). Pets and Nicotine come built in, with their usual stores filed by keyword.
- **Recurring**: detected bills and subscriptions, monthly total, price increases, ones that may have stopped. Change how often, mark one as not recurring (with undo), or add a missed one with **recurring** on its transaction.
- **Debt**: current payoff pace per account, promo rates (e.g. 0% until a date), and avalanche vs snowball vs your plan's order with extra payments. Warns when an order wouldn't clear a promo balance in time. Set each card's or loan's **Due day** and whether it's on **autopay**: Needs attention says when a payment is due in the next 5 days and hasn't been made, or was missed (no payment more than 2 days after the due date); autopay accounts only warn about missed ones. A payment is money arriving on the account in a transfer category, pending ones included, so manual accounts (a mortgage servicer, say) can't be checked.
- **Plan**: your debt payoff and savings plan, built around one number: the most you can spend each month and still make every payoff date (a 0% promo's end included). A spending slider shows each debt's payoff date as you drag, with last month and the 3-month average as reference points. Target dates are set right in the list. **Edit plan** covers income (paychecks, bonuses, raises, side income), one-off and monthly changes, savings goals with cost items, and **Import a written plan**, which reads a plan (e.g. a handoff from another AI chat) into the editor through Claude for you to check before saving. Plan vs actual compares each month with the plan, and it flags new charges on the card you're paying off.
- **Yearly bills** (Plan tab): bills that don't come every month (car insurance, registration, annual subscriptions, water every 3 months), each with its amount, next due date and how often it comes. Each gets a monthly share, what's still needed divided by the months left before it's due, with how much is set aside so far and whether it's on track, behind or fully set aside. Tap **Set aside** when you've put the month's share away (or **Set aside all**); Undo takes it back. When a due date has passed, the bill moves on to the next one and its amount comes off what was set aside. Yearly and quarterly charges the Recurring tab finds are suggested with the bank's amount and date for you to check and add, or wave off. The money counts as spoken for: weekly safe-to-spend takes this month's set-aside off like a bill, and Until payday holds back what's set aside so far (when it stays in checking) and this month's share. **Charged as** (the store name on your bank) lets the bill's own charge come out of the set-aside money instead of the week's spending.
- **Year**: a year's income, spending, left over and pre-tax savings against the same months of last year, spending by category (a month's average, last year, and month by month behind **Show months**), and a tax-time list: Taxes & Giving (with its transactions), Health, HSA and 401k contributions, interest paid, and an estimate of loan interest from each month's balance and rate (your lender's statement, a 1098 for a mortgage, has the real figure). **Download** gives the year's transactions, or every year's, as a CSV for a spreadsheet: splits come out as their parts, and amounts are bank style, money out negative and money in positive.
- **Older history** comes in on its own: SimpleFIN answers 90 days at a time, so after the first sync the app walks back 90 days at a time, a few windows a day, until your banks have nothing older. Accounts shows how far back each account goes.
- **Import from your bank** (Accounts tab): for anything older than your bank gives SimpleFIN. Download older history from the bank's website as QFX/OFX ("Quicken") or CSV, several files at once. The account is matched by its last 4 digits, and debit/credit signs are checked against transactions already in the app. Rows bank sync already has, and anything imported before, are skipped, with a preview of the counts before anything is saved.
- **Health**: warns when an account stops updating or a sync fails.
- **Home Assistant sensors and phone alerts** (Accounts → Home Assistant): see below.
- **Reconnected a bank?** Reconnecting at bridge.simplefin.org makes each account show twice: the old copy stops updating. Accounts offers **Merge into it** on the old copy, which moves its history into the new one and keeps your categories, splits and notes. Don't use Delete for this; it throws the history away. (Deleted already? Restore last night's backup in Backups, click Sync now, then merge.)
- **Backups** (Accounts tab): the database is copied nightly to the add-on's config folder (`/addon_configs/<id>_budget/backups`, last 7 kept; empty databases are never backed up). A new install restores the newest backup on its own when it starts with no data, and the Backups section can restore any backup by hand (what's replaced is saved as `before-restore.db`). To move data from another install, copy its newest `budget-YYYY-MM-DD.db` into that folder and restore it. The SimpleFIN connection and Claude sign-in are not backed up; reconnect them after a reinstall.

## Options

| Option | Purpose |
|---|---|
| `simplefin_setup_token` | Alternative to pasting the token in the UI; claimed once on start |
| `claude_code_oauth_token` | Fallback sign-in from `claude setup-token`; the in-app login is preferred |
| `claude_model` | `haiku`, `sonnet` (default) or `opus` |
| `api_token` | Required for requests that don't come through HA ingress (other add-ons, Claude Code on a PC). Enable the port under Network first. |
| `notify_service` | Home Assistant notify service for phone alerts, e.g. `mobile_app_pixel_9`. Leave blank to use the only phone with the Home Assistant app; set it when you have more than one. |

## Home Assistant sensors and phone alerts

The add-on talks to Home Assistant through the Supervisor (`homeassistant_api`), so there's nothing to set up. Outside Home Assistant (running on a PC) sensors and alerts are off, and Accounts says so.

Sensors, sent after each sync and every 30 minutes (Home Assistant forgets them when it restarts; they're back within half an hour):

| Sensor | State | Attributes |
|---|---|---|
| `sensor.budget_left_before_payday` | Lowest point of the Until payday account before payday (USD) | `account`, `balance_now`, `payday`, `lowest_on`, `keep_at_least`, `running_low`, `warning` |
| `sensor.budget_safe_to_spend_this_week` | What's left of this week's spending money (USD) | `weekly`, `spent`, `days_left`, `per_day`, `week_start`, `week_end` |
| `sensor.budget_next_card_payment` | Date of the next card or loan payment not yet paid | `account`, `amount` (last payment, else the minimum), `autopay`, `paid`, `status`, `days_until` |
| `sensor.budget_alerts` | How many money alerts hold right now | `alerts` (the messages), `kinds` |
| `sensor.budget_set_aside_this_month` | This month's set-aside for yearly bills (USD) | `still_to_set_aside`, `set_aside_so_far`, `behind`, `bills` |

Phone alerts, each switchable in Accounts → Home Assistant: checking may run low before payday (once per pay period); a card or loan payment due within a few days (3 unless you change it) that isn't on autopay and isn't paid yet (once a day until paid), or a missed payment (once); a category over its budget, rollover counted (once a month per category); this week's safe-to-spend used up (once a week); a yearly bill fund behind (once a month per bill). Several new alerts of one kind come as one notification. What was sent is kept in the database, so a restart doesn't resend it. Alerts that come up between 9 pm and 8 am wait until 8 am unless you switch that off. **Send a test alert** checks the phone. Tapping an alert opens Budget.

## For other add-ons

Send `Authorization: Bearer <api_token>` (not needed through ingress).

- `GET /api/summary`: net worth, this month's spend vs budget, over-budget categories, balances, recent charges, bills due in the next 7 days, connection issues, today's briefing text, the plan (debt-free date, next milestones, the card being paid off, warnings), this week's safe-to-spend, and `toReview` (charges waiting in the review queue). Since 0.8.0 also `forecast` (until payday: account, balance, payday, lowest point and date, warning text or null), `cardsDue` (card and loan payments missed or due soon, each with a message) and `owedToYou` (total, count and oldest date of charges waiting to be paid back). These warnings are not in `issues`, which stays about connections. Since 0.9.0 also `yearlyBills` (this month's set-aside, what's set aside so far, funds behind and bills due within 30 days, or null without yearly bills), and each `overBudget` item has `available` (the target plus what rolled over) and `carry`; with rollover on, over budget means over `available`.
- `GET /api/briefing?generate=1`: today's "anything to flag?" text (generated through Claude if it hasn't been yet today) plus the data behind it.
- `GET /api/export.csv?year=2026` (or `year=all`): the transactions as CSV, amounts bank style (money out negative).

## Development

See [CLAUDE.md](CLAUDE.md). Run from this folder with `npm run build && npm start`.
