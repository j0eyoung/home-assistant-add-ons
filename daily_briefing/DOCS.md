# Daily Briefing

Builds your day at a glance every minute, and a weekly look every half hour, and publishes them as Home Assistant sensors. A ready-made dashboard shows those sensors in big type, and you cast that dashboard to the TV through Home Assistant Cloud (Nabu Casa). The add-on's own page (sidebar **Briefing**) shows the same content on your phone, with **Today** and **Week** buttons at the top.

The TV shows a display only. The Google TV remote cannot press or scroll a cast dashboard, and the cards update live while it is on screen.

## Put it on the TV

1. **Create the dashboard.** Settings > Dashboards > Add dashboard > New dashboard from scratch. Title `Daily Briefing`, and set the URL to `daily-briefing`. Open it, tap the pencil, then ⋮ > Raw configuration editor.
2. **Paste the dashboard.** Open the add-on's page (sidebar **Briefing**), expand **Show it on the TV** and press **Copy dashboard**. Select everything in the raw editor, paste, Save. (The same text is in `dashboard.yaml` in this add-on's folder.)
3. **Cast it once to test.** Developer tools > Actions > UI mode > **Google Cast: Show dashboard view**. Pick the Google TV in the entity picker (it lists only Cast devices), set **Dashboard path** to `daily-briefing` and **View path** to `briefing`, then Perform action. Put the Samsung on the Google TV input first.
4. **Cast it every morning** with an automation (replace the entity with the one you picked in step 3):

```yaml
alias: Daily briefing on the TV
triggers:
  - trigger: time
    at: "07:00:00"
conditions:
  - condition: time
    weekday: [mon, tue, wed, thu, fri]
actions:
  - action: cast.show_lovelace_view
    data:
      entity_id: media_player.office_tv
      dashboard_path: daily-briefing
      view_path: briefing
```

If the cast is bright white, the cast session is using the light theme. Try Developer tools > Actions > `frontend.set_theme` with theme `default` and mode `dark`.

The dashboard also has a **Week** view (view path `week`). To put the week on the TV on Sunday evening, cast it the same way:

```yaml
alias: Weekly briefing on the TV
triggers:
  - trigger: time
    at: "18:00:00"
conditions:
  - condition: time
    weekday: [sun]
actions:
  - action: cast.show_lovelace_view
    data:
      entity_id: media_player.office_tv
      dashboard_path: daily-briefing
      view_path: week
```

If you pasted the dashboard before version 0.2.0, paste it again to get the Week view.

## Sections

Today (date, weather, sunrise and sunset, calendar events), Workout, Meals, Ski, Money, Shopping. Each one is a sensor, `sensor.daily_briefing_<section>`, whose state is a short headline and whose `lines` attribute holds the rows. A section that cannot be read shows **Unavailable**. **Off season** (Ski) and **Not set up** (Money) are normal until configured.

| Section | Comes from |
|---|---|
| Today | Home Assistant weather, sun and calendar entities. Holiday and birthday calendars are skipped unless you list them under Calendars. |
| Workout | Workout Tracker sensors (`sensor.workout_today`, `sensor.workout_streak`). |
| Meals | Meal Planner: today's meals, tomorrow's meals as the prep, and pantry items to use up. |
| Ski | Ski Assistant: best resort today. Shown November to April, or whenever a lift is running. |
| Money | Budget: safe to spend this week and the month so far (needs `api_token`). |
| Shopping | The `todo.shopping_list` list (change it under Shopping list). |

## The week

The weekly look covers the week from Monday to Sunday and is rebuilt every 30 minutes. Each part is a sensor, `sensor.daily_briefing_week_<part>`, plus `sensor.daily_briefing_week_summary` (its state is the week, such as `Nov 30 – Dec 6`). Like the daily sections, a part that cannot be read shows **Unavailable** and the others still show. A part you leave out of **Weekly sections** shows **Turned off** and its add-on is not read.

| Part | Comes from |
|---|---|
| Workouts | Workout Tracker's week (`/api/week`): workouts done against the plan, missed ones, what is still to do and the streak. On the weekly day it adds what next week holds. |
| Money | Budget (`/api/summary`, needs `api_token`): left of the weekly allowance, the month so far, bills due in the next 7 days, card payments due and yearly bills due within 30 days. |
| Meals | Meal Planner: the next 7 dinners, days with no dinner yet, and pantry items to use up. |
| Ski | Ski Assistant (November to April, or whenever a lift is running): the best day of the next 7, powder alerts and lifts open by resort. |

Nothing from work or from your calendars is in the weekly look, so the Week view is safe to cast.

## Options

- **Notify service / Morning phone summary / Morning time**: a short text summary at 07:00 by default. An add-on started after that time does not send it late.
- **Weekly phone summary / Weekly day / Weekly time**: one line per part of the week, on Sunday at 18:00 by default, once a week. An add-on started after that time on the weekly day does not send it late. Tapping it opens the add-on's page.
- **Weekly sections**: which parts the weekly look covers (`workouts`, `money`, `meals`, `ski`). Empty means all four.
- **Calendars**: calendar entities to include. Empty means all except holidays and birthdays.
- **Weather entity**: empty means `weather.home` or the first weather entity.
- **Budget API token**: the Budget add-on's `api_token`. A blank option is filled from the shared `addon_secrets.json`.
- **Refresh every (seconds)**: 30 to 600, default 60. A sensor is only written when its value changes. The weekly look is rebuilt every 30 minutes whatever this is set to.

The recorder keeps a history of every sensor change. To keep these out of it, add `sensor.daily_briefing_*` to the recorder's `exclude` list.
