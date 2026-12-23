# Changelog

## 0.10.1 - Newer Claude Models

### 🔧 Improvements
* **Sonnet and Opus are now Sonnet 5.6 and Opus 5.6.** Categories, Ask, the daily briefing, insights, receipts and plan import use the new version of whichever model you picked in the add-on's options. There's nothing to change.
* Claude Code inside the add-on is now 2.1.354 (it was 2.1.353), which the new models need.

## 0.10.0 - A New Look, Built for Your Phone

### ✨ New
* **A calmer design.** Rounded cards, big plain numbers and thin progress bars replace the green road-sign look. Green shows progress, red means over budget, amber means something needs a look.
* **Dark mode.** The app follows your phone or computer's light or dark setting. To pick one yourself, go to **More › Appearance** (saved on each device).
* **Tabs at the bottom on your phone**: Home, Activity, Budget, Plan and More. Recurring, Debt, Year, Accounts and Ask are under More. On a computer every page is in a sidebar on the left.
* **Home** starts with what's left to spend this month, then this week's safe to spend, until payday and charges to check, then each category with its bar.
* **Budget** shows each category as a row with a bar and what's left. Tap one to set its monthly target, roll over and Show on Home. The totals are at the top; Fill empty targets and Add category are at the bottom.
* **Activity** is lighter: days are quiet headings, each charge's category is a soft chip, and income shows in green. The first list is now called **To check**, the same as on Home.
* **Plan** opens with your spending limit as one big number. Savings goals get a progress bar, and on time, late and out of reach show as soft colored labels.

### 🔧 Improvements
* The app uses your device's own font, so it loads a little faster.
* The bar that appears when you select several transactions, and the small messages, now sit above the bottom tabs.

## 0.9.3 - Calmer Plan, Tidier Phone Screens

### 🔧 Improvements
* **The Plan no longer says "never" everywhere.** When the spending in your saved plan is more than your income covers after minimum payments, the Plan tab says so once, shows the payoff dates at the most you can spend and still make every date, and offers **Use … as my plan**. "Never at this spending" is now "out of reach at this level", and a date past the 10-year projection reads "over 10 yrs". The dashboard's Payoff plan box shows one line about it instead of a red label on every debt.
* **Needs attention stays on the Dashboard.** The full orange notice shows on the Dashboard and Accounts. Other tabs get a small orange count in the top bar that opens the Dashboard. Each issue that names a tab has a button that takes you there.
* **Safe to spend reads plainly**, for example "$40 over this week's $260" and "This month: $900 spent of $1,100".
* **Phone layouts.** On a phone the Budget table, the Recurring list and the Plan's month by month table show each row stacked with labels, so nothing scrolls sideways or gets cut off. What's left in each Budget category is always in view, and Recurring's "How often" choice is no longer squeezed to one letter.
* **Dates read the same everywhere**: "Dec 30" (with the year when it isn't this year) instead of "2026-12-30" in Recurring, Debt, the Plan, Accounts and Backups.
* **Blank dates show a button**, "Set a target" on the Plan and "Add" for a promo end date on the Debt tab, instead of the browser's empty "mm/dd/yyyy" mask.
* **Confirmations sit under the row.** Filling empty budget targets, disconnecting SimpleFIN, deleting an account, restoring a backup and starting the plan over now ask in a panel in the page instead of a browser pop-up.
* The To review cards use the page's width when there are only one or two, and their buttons (note, split, receipt, recurring) are bigger to tap.
* The Recurring tab says how much of its monthly total is loan payments, and why Safe to spend's Regular bills total is lower.
* Information that was only in a hover tooltip is on the page now (or was already shown under the name).

### 🐞 Fixes
* An account counted as "stopped updating" from the wrong day in the evening, because "3 days ago" was worked out in UTC. It uses your local date now.

## 0.9.2 - Bills on Their Days and a Cheaper Payoff Order

### 🌟 Features
* **Least interest payoff order.** The Debt tab has a new card, **Least interest: best order found**. It tries avalanche, snowball and every order of your debts (up to six), then keeps the one that costs the least interest. Avalanche puts a 0% promo balance last while the promo lasts, even behind a low-rate car loan, so the balance can still be there when the full rate starts. Least interest takes the promo end date into account: for example it pays a 21% card first, then the 0% card before its promo ends, then the car loan.

### 🐞 Fixes
* **Twice-a-month and monthly bills are expected on their real days.** A mortgage paid on the 1st and 15th was expected every 15.2 days (Dec 15, then Dec 30), so Until payday could warn about money running out on a day the bill isn't due. These bills now follow the days of the month they're scheduled on. A charge that posts a few days late because of a weekend or holiday doesn't move the schedule.
* A bill with a steady amount now counts what it charges now in Recurring's per-month figure, not its average over the past year. A payment that went down (say $1,600 to $1,500) no longer keeps counting the old amount.

## 0.9.1 - Whole Minimums on a Phone

### 🐞 Fixes
* **The estimated minimum payment is no longer cut off on a phone.** On the Debt tab, the Min / mo box was too narrow for an estimate like "1234 est.", so it showed only "1234 e". On a phone the APR, Min / mo and due-day boxes now fill their space under each label, and on a computer the Min / mo box is a little wider.

## 0.9.0 - Phone Alerts, Yearly Bills and Rollover

### 🌟 Features
* **Home Assistant sensors.** Budget now keeps five sensors in Home Assistant for dashboards and automations: what's left before payday, this week's safe-to-spend, the next card payment (date, amount, account), how many money alerts there are, and this month's set-aside for yearly bills. They update after each sync and every 30 minutes.
* **Phone alerts.** Budget can tell your phone when checking may run low before payday, a card or loan payment is due soon (not on autopay, not paid yet) or was missed, a category goes over its budget, this week's spending money is used up, or a yearly bill's fund falls behind. Switch each one on or off in Accounts → Home Assistant, choose how many days ahead to warn about card payments, and send a test alert. Each alert goes out once (a card payment due soon: once a day until it's paid), a restart doesn't send it again, and alerts that come up overnight wait until 8 am. It goes to the only phone with the Home Assistant app, or to the one you name in the new `notify_service` option.
* **Yearly bills, set aside monthly.** Car insurance, registration, annual subscriptions and other bills that don't come every month get their own list in the Plan tab. Each one shows what to set aside this month (what's still needed divided by the months left before it's due), how much is set aside so far, and whether it's on track, behind or fully set aside. Tap **Set aside** when you've put the month's share away (or **Set aside all**), and Undo if you didn't.
* **Suggestions from your charges.** Yearly and every-few-months charges the Recurring tab already finds show up under the list with the amount and date from your bank. Add one (and check the amount first) or wave it off with **Not a yearly bill**. Nothing is added on its own.
* **Budget rollover.** Turn on **Roll over** for a category in the Budget tab and what's left at the end of the month carries into the next, while overspending comes off it. The dashboard and the Budget tab show the carried amount under the category, and over budget counts it.

### 🔧 Improvements
* Money set aside for yearly bills isn't treated as free: weekly safe-to-spend counts this month's set-aside like a bill, and Until payday holds back what's set aside so far (unless you say the money moves to another account) plus this month's share. A yearly bill due before payday comes out on its due date.
* A yearly bill's own charge comes out of its set-aside money instead of the week's spending, and the Recurring tab's copy of it isn't counted twice.
* Changing a category's monthly target no longer changes what earlier months rolled over.
* The morning check and the summary for other add-ons also mention a yearly bill fund that's behind or a yearly bill due soon that isn't fully set aside.

### 🐞 Fixes
* On a phone, the bank-file import's account picker no longer makes the Accounts page scroll sideways when an account has a long name, and a manual account's balance field is wide enough to show the whole amount.

## 0.8.4 - Right Day in the Evening, Safer Exports

### 🔧 Improvements
* **Exported CSVs are safe to open in Excel.** A bank description, store or note that starts with `=`, `+`, `-` or `@` now gets a leading apostrophe, so Excel shows it as text instead of running it as a formula.
* **Ask and the read-only query stop at their row limit.** A question that would return an endless list no longer fills the add-on's memory before it is cut short.
* **Your bank connection details stay out of the log.** A broken saved SimpleFIN link, or a mistake in `addon_secrets.json`, is now reported without printing any part of the link or the keys.
* **Only Home Assistant's own pages can make changes.** A change sent from another website open in the same browser is turned away. When the app runs on a computer outside Home Assistant, it only answers pages served from that computer.
* The access token for Daily Briefing and scripts is checked in a way that doesn't leak how much of it was right.
* Updated the web server's request-reading library to fix a known way to tie it up with a crafted request.

### 🐞 Fixes
* **The app thought it was tomorrow every evening.** "Today" and "this month" were worked out in UTC, so from 5 pm in Colorado the app was already on the next day, and on the last evening of a month the dashboard opened on next month with nothing in it. Both now follow your own time zone.
* **Bank files with impossible dates or amounts are skipped.** A row dated the 45th of the 13th month, or with an absurd amount, used to be saved anyway. Those rows are now counted as invalid and left out.
* **A new manual account needs a name.** Leaving the name blank used to create an account called "undefined".
* A category change that points at a category that doesn't exist is now refused instead of saved.

## 0.8.3 - All the History Your Bank Has

### 🔧 Improvements
* Accounts shows how far back your history goes and whether older history is still coming in, and each account shows the date its transactions start.
* Charges you already imported from a bank file, or moved over when merging a reconnected account, aren't added a second time.

### 🐞 Fixes
* **History only went back about 90 days before you connected.** SimpleFIN hands out 90 days per request, and the first sync asked for a year in one go, so the rest never came. The app now goes back 90 days at a time, almost two years' worth each day, until your banks have nothing older, and the new charges get categorized as they come in. How far back depends on the bank.
## 0.8.2 - Right Payday for Twice-a-Month Pay

### 🔧 Improvements
* The Plan tab's Income section says which days of the month your paychecks come on.

### 🐞 Fixes
* **Until payday showed the wrong day for pay that comes twice a month.** It guessed the days from your last paycheck, so a paycheck moved to a Friday by a weekend threw every later date off (the 12th instead of the 14th). It now works out the rule from your recent paychecks, like "the 14th and the day before the last day", and moves a payday that falls on a weekend or bank holiday to the business day before. Pay that comes every week or two, or once a month, follows the same weekend and holiday rule.

## 0.8.1 - Pets, Nicotine and Easier New Categories

### 🌟 Features
* **Pets** category for pet food and supplies, the vet, pet insurance, grooming and boarding. Charges at places like Chewy, Petco, PetSmart, Trupanion, Healthy Paws and animal hospitals go there on their own, and Claude knows pet insurance belongs here rather than in Insurance.
* **Nicotine** category for vapes, pouches, cigarettes and cigars, picked on its own for smoke and vape shops. Like groceries, it counts against the week's safe-to-spend rather than as a regular bill.
* **Adding a category is a small form** in the Budget tab: a name and what it counts as (spending, income, pre-tax savings or a transfer), instead of two pop-ups where you typed the kind. After adding one, **Sort past charges** has Claude look through charges you haven't confirmed and move the stores that belong in it; the recent ones show up in To review so you can check them.

### 🔧 Improvements
* Earlier charges at those places move into Pets and Nicotine when you update, unless you picked or confirmed their category yourself. Nicotine bought at a gas station looks the same as fuel to the app, so move those by hand.
* A new category can't have the same name as one you already have, in any mix of capitals.

## 0.8.0 - Payday Forecast, Due Dates, Paid Back and the Year

### 🌟 Features
* **Until payday.** A new panel beside the month shows where your checking account goes before the next paycheck: the regular bills charged to it, card and loan payments due before payday, and everyday spending at your usual pace. It shows the lowest point and the day, and turns orange (with a line in Needs attention) if that drops below the amount you want to keep there, $200 unless you change it. Payday comes from your paycheck in the Plan tab.
* **Card and loan due dates.** Set each one's due day and whether it's on autopay in the Debt tab. Needs attention tells you when a payment is due in the next 5 days and hasn't been made, or when one was missed. Autopay cards only warn about missed payments. Each account shows when it's next due and when it was last paid.
* **Paid back later.** Put a charge someone will pay you back for (work travel, a shared bill) in the new Reimbursable category, or tap **paid back later** on it. It stops counting as spending and waits in the new **Owed to you** list in Transactions. When the money comes in, match it to the deposit (it then doesn't count as income either), or mark it paid back another way. The total owed shows in the month's figures.
* **Year tab.** The year's income, spending, what's left over and pre-tax savings against the same months last year, spending by category with a monthly average and month by month, and a tax-time list: Taxes & Giving with its transactions, Health, HSA and 401k contributions, interest paid, and an estimate of loan interest.
* **Download your transactions** as a spreadsheet (CSV) for a year or for everything, from the Year tab. Money out shows as negative, the way banks write it.

### 🔧 Improvements
* The morning check mentions a missed or soon-due payment, checking running low before payday, and money that has been owed to you for over a month.
* On a phone, the Debt tab shows each account as a block with its figures labelled, instead of a table you have to scroll sideways.
* Other add-ons reading the summary also get the payday forecast, payments due and what's owed to you.

## 0.7.0 - New Look

### 🌟 Features
* **A new look, built around a highway guide sign.** The dashboard opens on one green sign with the month: what's left of your budget, then each budgeted category with what's left, closest to running out first. A small marker on each bar shows how far through the month you are, so you can see at a glance which categories are ahead of pace.
* **Yellow only means over budget.** A category that's over turns sign-yellow with a diamond; categories you haven't spent in yet print grey; spending with no budget is listed separately so it doesn't make the month look over.

### 🔧 Improvements
* Safe to spend and charges to check sit in blue panels beside the sign on a computer and right under it on a phone.
* Income, pre-tax savings, net worth and tracked categories are one "in figures" row instead of four boxes. The Recurring tab's totals got the same treatment.
* Transactions: each day has a header that stays pinned at the top while you scroll, instead of a date on every row.
* Warnings are orange and errors red, like road signs; several warnings fold into one line with Details.
* A new typeface (Overpass, from the highway-sign family) ships with the app, so it works without the internet. Drawn icons replace the text arrows and ticks.
* The numbers no longer flash as $0 while a month loads.

## 0.6.1 - Merge Reconnected Accounts, Interest Category

### 🌟 Features
* **Merge an account into its replacement.** Reconnecting a bank at SimpleFIN gives its accounts new ids, so each one showed twice and the old copy stopped updating. Accounts now spots the old copy and offers **Merge into it**: its older transactions, balance history, debt settings and plan goals move to the new account, and charges both copies have are kept once with your categories, splits and notes. A copy of everything is saved first as before-merge.db.
* **Interest** category for interest and finance charges on cards and loans, picked automatically for charges like "INTEREST CHARGE ON PURCHASES". Like loan payments, it stays out of the Plan's spending and the weekly safe-to-spend, because the Plan already counts interest on your debts.

### 🔧 Improvements
* A newly connected or reconnected account now brings in its last 90 days of history instead of only the last week.
* "Needs attention" says when an account shows twice because of a reconnect, and the Delete prompt points to Merge instead.
* Accounts shows how many transactions each account has.

### 🐞 Fixes
* An American Express Blue Cash card connected from now on is set up as a credit card instead of a bank account.

If you already deleted an old copy, restore last night's backup in Accounts → Backups, click **Sync now**, then merge.

## 0.6.0 - Review New Charges, Better on Your Phone

### 🌟 Features
* **To review** (Transactions tab): charges from the last 60 days whose category is the AI's guess, one card each. Tap **Looks right**, pick another category, split it or add a receipt. **All look right** clears the rest at once. The Transactions tab and the dashboard show how many are waiting.
* **Fix it once.** After you change a category, the app asks "Always put this merchant in that category?" right under the charge, and says how many other charges it would move. No more OK/Cancel pop-ups.
* **Change several at once.** Tick transactions (in the queue or the full list) and move them all to a category from the bar at the bottom of the screen.
* **Claude learns from your fixes.** When it categorizes new charges, it now sees how you've categorized each merchant before.

### 🔧 Improvements
* **Built for the phone.** The tabs scroll sideways in one row, the dashboard shows two numbers per row, and transactions are stacked rows with a ⋯ button for note, split, receipt and recurring. Buttons are bigger on touch screens, and tapping a field no longer zooms the page on iPhone.
* Safe to spend is now the first thing on the dashboard, and headline numbers are in whole dollars.
* Spending by category lists what you've spent on this month; categories with nothing yet are behind **Show**.
* Notes and "mark as recurring" open right under the transaction instead of in a pop-up, and how often is picked from a list instead of typed.
* Text in tables wraps instead of being cut off with "…". The Plan's payoff list stacks on a phone.
* Cash flow shows the last six months on a phone so the labels fit.
* "Re-run AI categories" leaves alone the AI picks you've confirmed.

## 0.5.7 - Tells You When Claude Isn't Connected

### 🔧 Improvements
* **"Needs attention" now says when transactions are waiting for a category because Claude isn't connected** (a new install or a reinstall has to be connected again in Accounts). It also shows when the AI step fails, with the reason, instead of silently leaving everything as Other.
* **Connecting Claude categorizes the waiting transactions on its own.** No need to click "Re-run AI categories" afterwards.

### 🐞 Fixes
* "Re-run AI categories" now tells you to connect Claude when it isn't, instead of doing nothing.

## 0.5.6 - Restore Backups, Weekly Safe-to-Spend, Import From Your Bank

### 🌟 Features
* **Backups in Accounts.** See the nightly backups, back up now, and restore any of them with one click (what you had before is saved as before-restore.db first). To move data from another install, copy its newest budget-YYYY-MM-DD.db into the backups folder shown there and restore it. A new install with no data also picks up the newest backup on its own.
* **Safe to spend this week** at the top of the dashboard: your plan's monthly spending limit minus regular bills (mortgage, utilities, insurance, subscriptions), as a weekly amount, with what's left this week and per day.
* **Import from your bank** (Accounts): download older history from your bank as QFX/OFX or CSV, several files at once. The account is matched by its last 4 digits, debit and credit signs are checked against transactions already in the app, and anything bank sync or an earlier import already has is skipped, with a preview before anything is saved.

### 🔧 Improvements
* The payoff card shows the most you can spend for each date instead of "not in 10 years".
* Bonuses can be set per month (for example a bigger February bonus) and are read from your deposits.

### 🐞 Fixes
* Saving a plan no longer clears a debt's APR or minimum when only some of its fields were sent.

## 0.5.5 - Moved to the Shared Add-ons Repository

### 🔧 Improvements
* Budget now lives in the shared home-assistant-add-ons repository and is built as a ready-made image. It fills blank options from the shared secrets file on the Green. It's a separate add-on from the old Budget, so it starts empty: reconnect SimpleFIN and Claude, then restore a backup or import your history.

## 0.5.0 - Payoff Plan

### 🌟 Features
* **Plan tab.** Debts and savings goals in order with target dates, the most you can spend each month and still make every date, a spending slider that updates the dates as you drag, income with raises and bonuses, plan vs actual, and an import that reads a written plan with Claude.
* **Debt tab** now handles promo rates (like 0% until a date) and warns when a payoff order wouldn't clear a promo balance in time.

## 0.4.0 - Receipts and Recurring Controls

### 🌟 Features
* Take a photo of a receipt and Claude splits the charge into categories for you to confirm.
* Change how often a bill repeats, mark something as not recurring (with undo), or add one that was missed.
