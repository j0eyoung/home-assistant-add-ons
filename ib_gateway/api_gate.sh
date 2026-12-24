#!/bin/bash
# Runs once per connection to an API port (run_socat.sh starts it) and decides whether the caller gets through.
#
# IBKR's API has no login of its own: whoever can connect can read the account and place orders. So the caller's
# address is the login. It must match an entry in the add-on's allowed_clients option: another add-on's hostname,
# one address, or a range such as 192.168.1.0/24. Hostnames are looked up on every connection, because an add-on
# gets a new address when it restarts. Anything that can't be checked is refused.
#
# socat passes the caller's address in SOCAT_PEERADDR and connects this script's input and output to the caller.

set -f # entries are split on spaces below; never let one expand as a file pattern
peer="${SOCAT_PEERADDR:-}"
port="$1"

# Dotted IPv4 -> a number, so ranges can be compared. Fails for anything that isn't a plain IPv4 address.
to_number() {
    [[ "$1" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
    local a=$((10#${BASH_REMATCH[1]})) b=$((10#${BASH_REMATCH[2]})) c=$((10#${BASH_REMATCH[3]})) d=$((10#${BASH_REMATCH[4]}))
    ((a <= 255 && b <= 255 && c <= 255 && d <= 255)) || return 1
    echo $(((a << 24) | (b << 16) | (c << 8) | d))
}

allowed() {
    local who entry net bits mask one found
    who="$(to_number "$peer")" || return 1
    for entry in ${API_ALLOWED_CLIENTS:-}; do
        if [[ "$entry" == */* ]]; then # a range
            net="$(to_number "${entry%/*}")" || continue
            bits="${entry#*/}"
            [[ "$bits" =~ ^[0-9]{1,2}$ ]] && ((10#$bits <= 32)) || continue
            bits=$((10#$bits))
            mask=$((bits == 0 ? 0 : (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF))
            (((who & mask) == (net & mask))) && return 0
        elif one="$(to_number "$entry")"; then # one address
            ((who == one)) && return 0
        else # a hostname: every address it has right now
            while read -r found _; do
                [[ "$found" == "$peer" ]] && return 0
            done < <(timeout 5 getent ahostsv4 "$entry" 2>/dev/null)
        fi
    done
    return 1
}

if [[ "$port" =~ ^[0-9]+$ ]] && allowed; then
    echo ".> API connection from ${peer} accepted" >&2
    exec socat STDIO "TCP:127.0.0.1:${port}"
fi

# Refused: say so in the add-on log, at most once a minute per caller so a port scan can't flood it.
stamp="/tmp/api_refused_${peer//[^0-9.]/_}"
printf -v now '%(%s)T' -1
last="$(cat "$stamp" 2>/dev/null)"
if ! [[ "$last" =~ ^[0-9]+$ ]] || ((now - last >= 60)); then
    echo "$now" >"$stamp"
    echo ".> API connection from ${peer:-an unknown address} refused: not in allowed_clients (Configuration tab)" >&2
fi
# Take what the caller has already sent before hanging up; otherwise socat logs an error for every refusal.
read -r -t 0.3 -N 65536 _ 2>/dev/null
exit 0
