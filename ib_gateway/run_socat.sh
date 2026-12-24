#!/bin/bash
# Replaces the image's scripts/run_socat.sh (its scripts/common.sh starts it by this name): forward the API port
# other programs connect to (4003 live, 4004 paper) to the gateway's own local-only port.
#
# The image's version lets anyone who can reach the port straight through. This one hands every connection to
# api_gate.sh first, which only connects callers listed in the add-on's allowed_clients option.
set -Eo pipefail

LOCAL_PORT="$API_PORT"
# shellcheck disable=SC2153
PUBLISHED_PORT="$SOCAT_PORT"

# One forwarder per port. The image avoids starting a second one by looking for its own socat command line,
# which ours doesn't match, so hold a lock instead. socat is started without the lock (9>&-) so that only this
# loop holds it, not connections that outlive it.
exec 9>"/tmp/api_forward_${PUBLISHED_PORT}.lock"
flock -n 9 || exit 0

while true; do
    printf ".> API port %d (%s) open to: %s\n" "${PUBLISHED_PORT}" "${TRADING_MODE}" "${API_ALLOWED_CLIENTS:-nobody}"
    socat "TCP4-LISTEN:${PUBLISHED_PORT},fork,reuseaddr" "EXEC:/usr/local/bin/api_gate.sh ${LOCAL_PORT}" 9>&-
    sleep "${SSH_RESTART:-5}"
done
