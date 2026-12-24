# Changelog

## 0.2.0 - 2026-12-23
- The API ports now only answer callers listed in the new `allowed_clients` option, which starts with the Trading Terminal add-on alone. Before this, any other add-on (and anything on your network, once a port was opened in the Network section) could connect, and IBKR's API asks for no login: it could read the account and place orders, past the Trading Terminal's PIN and order limits.
- Nothing to do if you only use the Trading Terminal. If another program connects to port 4003 or 4004, add its add-on hostname or its computer's address to `allowed_clients`; a refused caller's address is written to this add-on's log.
- The build now stops if the IB Gateway image it is built on changes how it opens those ports.

## 0.1.3 - 2026-10-02
- New switches, on by default: `skip_order_warnings`, `allow_trading_without_market_data` and `relogin_after_2fa_timeout`. With nobody at the screen, IBKR's warning pop-ups could hold API orders indefinitely; the Trading Terminal still asks you to review and submit every order.

## 0.1.2 - 2026-10-02
- Separate paper and live logins (`paper_username` / `paper_password`, `live_username` / `live_password`); `trading_mode` can also be `both`. Re-enter your login after updating.
- Default time zone is now America/Denver.

## 0.1.1 - 2026-10-02
- Fixed the build (Home Assistant was swapping in its own base image).

## 0.1.0 - 2026-10-02
- First release: headless IB Gateway built on gnzsnz/ib-gateway-docker.
