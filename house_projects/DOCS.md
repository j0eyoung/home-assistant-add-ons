# House Projects

Plan house updates room by room: what you picked and the options you looked at, what to measure first, a dated
log of decisions, a shopping list by store that your phone and laptop share, planned against spent, and an
auction watch list.

## Getting started

1. Install the add-on and start it. It opens from the sidebar (**House**); nothing is published on your network.
2. Open the **⋯** menu and import your list (a House Projects `.json` file), or tap **Try the sample house**.
3. Pin the page to your phone's home screen from the Home Assistant app if you want it one tap away in the store.

## The import file

The same format as **Download a backup**, so a backup can always be imported again:

```json
{
  "format": "house-projects",
  "version": 1,
  "settings": {"premium_pct": 13, "tax_pct": 8.81},
  "rooms": [
    {
      "name": "Office",
      "notes": "Dedicated office; guest bed moves to the yoga room.",
      "items": [
        {"name": "Chair mat, 36 x 48 in, clear", "status": "buy", "source": "buy", "qty": 1, "price": 46.32,
         "store": "Walmart", "link": "https://...", "notes": "Low-pile carpet.",
         "measures": [{"what": "Desk footprint", "result": "", "done_on": null}],
         "alternates": [{"name": "...", "price": 39.99, "store": "...", "link": "", "notes": ""}]}
      ],
      "measures": [{"what": "Closet floor", "result": "24 x 24 in", "done_on": "2026-11-27"}],
      "decisions": [{"date": "2026-11-27", "text": "Desk stays in its corner by the door."}]
    }
  ],
  "auctions": [
    {"title": "Over-the-range microwave, stainless", "lot": "413782", "url": "https://...", "house": "Roller Auctions",
     "room": "Office", "for_item": "Chair mat, 36 x 48 in, clear", "closes_at": "2026-12-03T14:00",
     "current_bid": 9, "max_bid": 90, "status": "watching", "notes": ""}
  ]
}
```

- `status`: `choose`, `measure`, `buy`, `ordered`, `bought`, `installed` or `dropped`.
- `source`: `buy` (you pay), `gift` (someone else is getting it) or `have` (you already own it).
- `price` is the price of one; `paid` is what you actually paid in all, when it differs.
- Links must start with `http://` or `https://`.
- **Add what's new** matches rooms by name, items by room and name, decisions by room, date and text, and auction
  lots by lot number (or title). Anything already in the app is left exactly as it is.
- **Replace everything** writes a backup to `backups/` in the add-on's config folder first (the newest ten are kept).

## Where the data lives

`house_projects.db` in the add-on's own config folder (`/addon_configs/<slug>/` on the host), so it survives updates
and is part of Home Assistant backups.
