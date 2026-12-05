# Changelog

## 0.2.0 - Weekly Briefing

### 🌟 Features
* **A weekly look.** Workouts done against the plan (and what's missed or still to do), money left of the weekly allowance with the bills due in the next 7 days, the next 7 dinners and what to use up from the pantry, and in ski season the best day of the week with the lifts open. Each part works on its own: if one add-on can't be reached it shows "Unavailable" and the rest still show.
* **A Week view for the TV.** The ready-made dashboard has a second view, `week`, in the same big type. Paste the dashboard again to get it; the add-on's Documentation tab has a Sunday-evening automation that casts it.
* **Today and Week on your phone.** The add-on's page has Today and Week buttons at the top.
* **A weekly phone summary**, one line per part, on Sunday at 18:00 by default. Change the day and time, or turn it off, on the Configuration tab. Like the morning summary, it is not sent late if the add-on starts after that time.
* New sensors: `sensor.daily_briefing_week_workouts`, `_week_money`, `_week_meals`, `_week_ski` and `_week_summary`, written only when they change.

### 🔧 Improvements
* **Weekly sections** on the Configuration tab picks what the weekly look covers. A part you leave out shows "Turned off" and its add-on isn't read for the week.
* Nothing from work or from your calendars is in the weekly look, so the Week view is safe to cast.
* The weekly summary has its own notification, so it doesn't replace the morning one on your phone.

## 0.1.3 - Ongoing Events, Long Calendars, No More Due Today

### 🐞 Fixes
* **Events that started before today now show.** A trip, conference or overnight event that began on an earlier day and is still going today shows as "All day", or "Until 3:30 PM" when it ends today. Before, only events starting today were listed.
* **"1 day left in the week"** on the last day of the budget week, instead of "1 days".

### 🔧 Improvements
* **Due today is gone.** It listed the Home Maintenance and Work Tracker add-ons, which have been retired, so the section and the Work Tracker API key option are removed. The TV dashboard has one card fewer: paste the new `dashboard.yaml` (or delete the Due today card) to match.
* **A busy calendar fits the TV card.** Today shows the first 10 events and "+ N more", like the Shopping card.
* **Long words wrap at the edge of a card** instead of breaking anywhere in the middle of a word on the add-on's page.
* Updated the add-on's web server libraries, which clears a set of published security advisories.

## 0.1.2

- Fixed: the add-on did not show up in the Home Assistant add-on store. The Calendars option was declared in a form Home Assistant rejects, so it skipped the whole add-on.

## 0.1.1

- Removed the Friends section: the dashboard has 7 cards and `sensor.daily_briefing_friends` is no longer published (a copy made by 0.1.0 disappears when Home Assistant restarts). The add-on no longer talks to Friend Reminder.

## 0.1.0

First version.

- Builds your day at a glance every minute: Today (date, weather with the day's high and low, sunrise and sunset, calendar events), Workout, Meals, Friends, Due today (home maintenance and work tasks), Ski (in season), Money and Shopping.
- Every section works on its own: if one source is down it shows "Unavailable" and the others still show. Ski shows "Off season" and Money or Work show "Not set up" until their tokens are filled.
- Publishes each section as a Home Assistant sensor (`sensor.daily_briefing_today`, `_workout`, `_meals`, `_friends`, `_due`, `_ski`, `_money`, `_shopping` and `_summary`). A sensor is only written when its value changes.
- Ships a ready-made TV dashboard (`dashboard.yaml`, also behind the "Show it on the TV" button on the add-on's page). Cast it with `cast.show_lovelace_view` through Nabu Casa. The add-on's Documentation tab has the steps and a morning automation.
- The add-on's own page (sidebar "Briefing") shows the same content for your phone.
- Optional morning summary on your phone at a time you choose (07:00 by default). An add-on started after that time does not send it late.
- Reads the other add-ons over Home Assistant's internal network and never writes to them. Nothing is stored on disk.
