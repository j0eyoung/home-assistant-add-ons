#!/bin/bash

# Database (and backups/ before an import replaces everything) in the add-on's own config folder so it survives updates
export DB_PATH="/config/house_projects.db"

python3 db.py

# Web UI and API through Home Assistant ingress only.
# --no-access-log: an access log line for every request would be written to the eMMC journal.
exec uvicorn api:app --host 0.0.0.0 --port 8507 --no-access-log
