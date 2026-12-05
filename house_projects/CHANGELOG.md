# Changelog

## 0.1.1 - Your Own Sales Tax

### 🔧 Improvements
* **Sales tax starts at 0 until you set your own rate.** The auction watch list used to assume one particular sales tax rate. Set your local rate (and the auction house's buyer's premium) under **Auction fees** in the menu; until you do, the watch list says that no sales tax is included yet. If you already saved your fees, or imported a file that had them, nothing changes.
* **A new sample house.** The sample house is now a den, a garage workshop and a sunroom with made-up items, prices and shops, and loading it no longer sets your fees. The import example in the documentation and the hints in the auction form are made up too.

## 0.1.0 - Room by Room

### 🌟 Features
* **Every room's picks in one place.** Each room is a card with its own paint-chip colour, what's still to choose, measure or buy, how much is planned and how many items are done. Tap a room to see its items grouped by status: To choose, Measure first, To buy, Ordered, Bought, Installed. Dropped items stay out of the way under **Show dropped**.
* **Items with their options.** An item has its price, how many, store, link and notes, and who pays: you, a gift, or something you already have (gifts and things you have are left out of your spending). Add the other picks you looked at as options; **Use this instead** swaps them, keeps the old pick as an option, moves a still-to-choose item to To buy, and writes it in the room's decision log. Undo puts it back.
* **A dated decision log per room.** Write down what you decided as you go. Picking an option or dropping an item adds a line on its own.
* **Measure first.** Everything you need to measure before buying, by room. Type the result and it's done; when an item's last measurement is in, the item moves to To buy (with Undo). Done measurements stay listed with their results.
* **A shopping list by store that your phone and laptop share.** To-buy items are grouped by store with each store's total. Ticks are saved in Home Assistant, so a tick on your phone shows on the laptop within seconds. With no signal in the store, ticks are kept on the phone and sent when you're back online. **Finish trip** marks the ticked items Bought (one store or all), with Undo. Ordered items and gifts on the way wait under **On the way** until you tap **It's here**.
* **Planned against spent.** The Money tab shows what's planned, spent and left, for the house, each room and each store, and says when items without a price make a total a floor.
* **Auction watch list.** Lots you're watching, sorted by when they close, with the current bid and the most you'll bid shown with the buyer's premium and tax added (set both in the menu). Update a bid in one line; **Won it** can mark the item it was for as Bought at the real total.
* **Import, back up and a sample house.** Import a House Projects file from the menu: the preview shows what will be added and lists anything wrong in the file first. **Add what's new** never changes what's already in the app; **Replace everything** saves a backup in the add-on's folder first. **Download a backup** gives you everything in one file. A sample house is there to try things on.
