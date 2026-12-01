"""Hard order-size limits, from the add-on's max_order_value and max_order_shares options (blank or 0 = no limit).

They stop an order that opens or adds to a position. Selling shares you hold (closing or trimming) and buying
back a short you hold are never stopped, so a limit can't trap you in a position."""
from __future__ import annotations

from . import config


def _closes_only(side: str, qty: float, held: float | None) -> bool:
    """True when the order only reduces a position the broker says you hold."""
    if held is None:
        return False
    if side == "sell":
        return held > 0 and qty <= held + 1e-9
    return held < 0 and qty <= -held + 1e-9


def on() -> bool:
    return bool(config.MAX_ORDER_VALUE or config.MAX_ORDER_SHARES)


def problem(req, unit_price: float | None, held: float | None) -> str | None:
    """Why this order breaks a limit, or None. `held` is the position in this symbol (negative = short),
    or None when the broker couldn't say."""
    if not on():
        return None
    if _closes_only(req.side, req.qty, held):
        return None
    unit_word = "contracts" if req.is_option else "shares"
    if config.MAX_ORDER_SHARES and req.qty > config.MAX_ORDER_SHARES:
        return (f"{req.qty:g} {unit_word} is over your limit of {config.MAX_ORDER_SHARES:g} {unit_word} per order "
                "(max_order_shares on the add-on's Configuration tab). Nothing was sent.")
    if config.MAX_ORDER_VALUE:
        try:
            unit = float(unit_price) if unit_price else 0.0
        except (TypeError, ValueError):
            unit = 0.0
        if unit <= 0:
            return ("Your order value limit is on and this order has no price to check it against. Use a limit "
                    "order, or try again once a quote has loaded. Nothing was sent.")
        value = req.qty * unit * (100 if req.is_option else 1)
        if value > config.MAX_ORDER_VALUE:
            return (f"This order is about ${value:,.0f}, over your limit of ${config.MAX_ORDER_VALUE:,.0f} per order "
                    "(max_order_value on the add-on's Configuration tab). Nothing was sent.")
    return None
