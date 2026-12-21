# Ski Assistant

## The Today tab

Today answers the morning question on one screen:

- **The next five days** along the top, with the best one marked. Tap a day to plan it.
- **The sign:** the resort worth it that day, the fresh snow, the high and the gusts.
- **The amber board:** when to leave and the drive, with **I'm going** (it puts the packing list on your Home Assistant to-do list). For today, live CDOT alerts on that resort's roads show on the board too.
- **Why that resort:** the score out of 100, part by part (fresh snow 40, wind 15, temperature 10, crowds 15, drive 20, and the learning points on a skis day).
- **On the mountain, What to bring and Getting there.**
- **All resorts** that day, ranked. Tap one to see it in place of the best pick.

**Leaving from** and **Skis day** at the top change every pick on the page. The 15-day snow for every resort and the radar are under **Forecast**.

## Dashboard card

The add-on keeps `sensor.ski_best_bet` up to date every 15 minutes: the best resort and day in the next five days, with fresh snow, the high, gusts, when to leave and the drive. When a calendar is set in Settings, it only picks days you're free.

To put it on a dashboard: **Edit dashboard → Add card → Manual**, and paste:

```yaml
type: markdown
title: Ski
content: >-
  {% set b = 'sensor.ski_best_bet' %}
  {% if states(b) not in ['unknown', 'unavailable'] %}
  **{{ states(b) }}**, {{ state_attr(b, 'day') }}: {{ state_attr(b, 'fresh_in') }}″ fresh,
  high {{ state_attr(b, 'high_f') }}°F, gusts {{ state_attr(b, 'gust_mph') }} mph

  Leave **{{ state_attr(b, 'leave_at') }}**, {{ state_attr(b, 'drive') }} drive

  [Open Ski Assistant]({{ state_attr(b, 'panel') }})
  {% else %}No pick yet.{% endif %}
```

Its attributes: `date`, `day`, `fresh_in`, `high_f`, `gust_mph`, `leave_at`, `drive`, `next_best`, `panel` (the link to this add-on's page). The add-on also keeps `sensor.ski_best_today` (today's top resort) and `sensor.ski_days_this_season`.

## The ski entities, and MQTT

The add-on keeps four entities up to date every 15 minutes:

| Entity | What it holds |
|---|---|
| `sensor.ski_best_bet` | The best resort and day in the next five days (the card above). |
| `sensor.ski_best_today` | Today's top resort, with `score`, `fresh_in` and `leave_at`. |
| `sensor.ski_days_this_season` | Days on snow since September 1. |
| `binary_sensor.ski_powder_day` | On when today's top open resort has at least the **powder alert** depth of fresh snow (the add-on's Configuration tab). Its attributes: `resort`, `fresh_in`, `leave_at`, `threshold_in`. |

**With the Mosquitto broker add-on installed** (and the MQTT integration set up), they are made through MQTT discovery and grouped under a **Ski Assistant** device. Then they have unique ids, so you can rename them, put them in an area and keep their history, they come back straight away after Home Assistant restarts, and they show as unavailable while the add-on is stopped. The first time, the add-on clears the old entities so the new ones keep the same entity ids and the card above keeps working.

**Without a broker** they are written straight into Home Assistant, as before: they work in cards and automations but can't be edited in the UI, and they're missing for up to 15 minutes after Home Assistant restarts.

An automation can start your powder morning from `binary_sensor.ski_powder_day` turning on, for example:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.ski_powder_day
    to: "on"
actions:
  - action: notify.notify
    data:
      message: "Powder at {{ state_attr('binary_sensor.ski_powder_day', 'resort') }}: leave {{ state_attr('binary_sensor.ski_powder_day', 'leave_at') }}."
```

## Picking only days you're free

Under **More → Settings**, set **Calendar for free days** to one of your calendars (for example `calendar.work`). A day counts as busy when a timed event overlaps 8am to 3pm; all-day events such as holidays and birthdays don't count. The best bet is always a free day, and busy days show **Busy** under their snow total.

## Where leave times start

Leave times and drive times start from the first line of **Departure points** under **More → Settings** (name, latitude, longitude). Until you change it, that is a placeholder in downtown Denver, and the Today tab reminds you.

## Resorts that aren't open

A resort whose report says it isn't open for the season yet (or has closed for it), or that has no lifts running in the middle of the day, drops to the bottom of the **All resorts** list on the Today tab and is never the best bet. A resort you add without a live report is always treated as open.

## Skis days

Tick **Skis day** on the Today tab when you're skiing rather than riding (it's remembered). A quarter of the score then goes to learning:

- **Open greens and blues (10 points):** from today's live report. A groomed one counts fully and an ungroomed one half, and 12 or more gets all 10. Keystone's report doesn't say which runs are open, so it gets the middle value of the other resorts.
- **How much of the mountain is green or blue (5 points).**
- **The snow surface (5 points):** none when the snow stays firm and icy all day, half when it's firm first thing but softens by midday.
- **Wind and light (5 points):** calm wind, and clear enough skies to see the bumps.

The open runs are today's, used for every day you plan: early in the season what's open now is the best guess for the next few days.

**Firm snow** is forecast for the morning after a thaw (a high of 34°F or more, or rain) and a hard refreeze (a low of 28°F or less), unless 2 inches fell overnight to cover it. **Flat light** means 85% cloud or more from 9am to 3pm.

## Open lifts and trails, and the trail map

Each resort page shows how many lifts and trails are open, and **Open right now** lists them by name, from the feeds the resorts' own websites use: MtnPowder (Winter Park, Arapahoe Basin, Steamboat), POWDR (Copper, Eldora) and Aspen Snowmass's own report (all four mountains). Keystone's site blocks the add-on, so it only has lift and run counts from OnTheSnow, without names. These are unofficial feeds, so a resort can drop out for a while if its site changes.

The trail map draws each resort's runs and lifts from OpenStreetMap (the data OpenSkiMap shows) and colours them by matching names with the resort's report, which finds about 9 in 10 runs. A run the report names but the map can't find is listed under the map. **Learner view**, above the map, makes open groomed greens and blues stand out, fades the blacks and park, and zooms to the easy runs.

On a phone, tap the map to open it full screen; Close or the back button returns to the page. Tap a line for its name, or tap a lift or trail in **Open right now** to find it on the map. Run names appear once you zoom in. The runs and lifts for the built-in resorts ship with the add-on; for a resort you add in `ski_resorts.json`, the first map is fetched from OpenStreetMap and can take a minute.
