# Wraps https://github.com/gnzsnz/ib-gateway-docker so its settings come from the add-on's
# Configuration tab (/data/options.json) instead of docker environment variables.
# Base image fixed here on purpose: Home Assistant passes its own Alpine base as BUILD_FROM,
# so that argument is deliberately not used.
FROM ghcr.io/gnzsnz/ib-gateway:stable

USER root
RUN apt-get update && apt-get install -y --no-install-recommends jq && rm -rf /var/lib/apt/lists/*
COPY addon_run.sh /addon_run.sh
COPY api_gate.sh /usr/local/bin/api_gate.sh

# The image opens its API ports from scripts/run_socat.sh, which lets anyone who can reach them connect. Ours
# replaces it and checks the caller first (allowed_clients). If a newer image opens the ports some other way,
# stop the build here: no update is better than an update with the order API open again.
RUN test "$(grep -l 'TCP-LISTEN' /home/ibgateway/scripts/*.sh)" = /home/ibgateway/scripts/run_socat.sh \
    && grep -q 'run_socat.sh' /home/ibgateway/scripts/common.sh
COPY --chown=1000:1000 run_socat.sh /home/ibgateway/scripts/run_socat.sh
RUN chmod 755 /addon_run.sh /usr/local/bin/api_gate.sh /home/ibgateway/scripts/run_socat.sh

# Starts as root only to read /data/options.json, then drops to the image's normal user.
CMD ["/addon_run.sh"]
