# j0eyoung's Home Assistant Add-ons

Add this repository in Home Assistant: **Settings > Add-ons > Add-on Store > ⋮ > Repositories**, then paste
`https://github.com/j0eyoung/home-assistant-add-ons`.

| Add-on | What it does |
|---|---|
| [Budget](budget) | Personal budgeting with SimpleFIN bank sync and Claude AI. |
| [Trading Terminal](trading_terminal) | Market data, research and paper/live trading through Alpaca and Interactive Brokers. |
| [IB Gateway](ib_gateway) | Headless Interactive Brokers Gateway for the Trading Terminal. |
| [Ski Assistant](ski_assistant) | 16-day snow forecasts for Colorado resorts (ECMWF + GFS), Daily Snow, radar, powder alerts, best-day picks, leave times that beat I-70 traffic, season log. |
| [Daily Briefing](daily_briefing) | Your day at a glance on the TV: date, weather, calendar, workout, meals, what's due, ski, money and shopping. Home Assistant sensors plus a ready-made dashboard to cast, and an optional morning summary on your phone. |
| [House Projects](house_projects) | House updates room by room: picks and their options, a decision log, a measure-first list, a shopping list by store that phone and laptop share, planned against spent, and an auction watch list. |
| [Claude Chat](claude_chat) | Chat with Claude Code about your Home Assistant, like the Claude desktop app: streamed replies, readable approvals, undo, a config check before restarts, and a home screen with what needs attention. |

Images are built by GitHub Actions for `aarch64` and `amd64` and published to GHCR, so Home Assistant only downloads them.

## Shared secrets

Instead of typing the same keys into every add-on, copy [addon_secrets.example.json](addon_secrets.example.json) to `addon_secrets.json` in the Home Assistant config folder and fill in the keys. Blank add-on options are filled from it at start; an option set in an add-on's Configuration tab always wins.
