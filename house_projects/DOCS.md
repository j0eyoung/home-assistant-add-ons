# House Projects

Plan house updates room by room: what you picked and the options you looked at, what to measure first, a dated
log of decisions, a shopping list by store that your phone and laptop share, planned against spent, and an
auction watch list.

## Getting started

1. Install the add-on and start it. It opens from the sidebar (**House**); nothing is published on your network.
2. Open the **⋯** menu and import your list (a House Projects `.json` file), or tap **Try the sample house**.
3. If you watch auctions, set your **Sales tax %** (your local rate) and the auction house's **Buyer's premium %**
   under **Auction fees** in the same menu. Sales tax starts at 0 until you set it.
4. Pin the page to your phone's home screen from the Home Assistant app if you want it one tap away in the store.

## The import file

The same format as **Download a backup**, so a backup can always be imported again:

```json
{
  "format": "house-projects",
  "version": 1,
  "settings": {"premium_pct": 11.5, "tax_pct": 6.5},
  "rooms": [
    {
      "name": "Den",
      "notes": "Cosier for film nights, with room for the board games.",
      "items": [
        {"name": "Bookcase, 5 shelves, walnut finish", "status": "buy", "source": "buy", "qty": 1, "price": 142.5,
         "store": "Maple Lane Furniture", "link": "https://...", "notes": "Has to clear the window trim.",
         "measures": [{"what": "Wall width beside the window", "result": "", "done_on": null}],
         "alternates": [{"name": "...", "price": 118.25, "store": "...", "link": "", "notes": ""}]}
      ],
      "measures": [{"what": "Alcove depth", "result": "13.75 in", "done_on": "2026-10-06"}],
      "decisions": [{"date": "2026-10-06", "text": "The rug stays; pick colours that go with it."}]
    }
  ],
  "auctions": [
    {"title": "Bookcase, 5 shelves, oak", "lot": "A-1042", "url": "https://...", "house": "Sample Auction House",
     "room": "Den", "for_item": "Bookcase, 5 shelves, walnut finish", "closes_at": "2026-10-30T18:30",
     "current_bid": 14.5, "max_bid": 62.5, "status": "watching", "notes": ""}
  ]
}
```

- `settings` is optional: `premium_pct` is the auction house's buyer's premium and `tax_pct` your local sales tax,
  both in percent. Merging a file only uses them when you haven't saved your own fees yet.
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
