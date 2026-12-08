#!/bin/bash
set -euo pipefail
export TRIM_SERVICE_PORT=""
export TRIM_APPDEST=/tmp/gyresource-app
export TRIM_PKGVAR=/tmp/gyresource-state
export TRIM_DATA_SHARE_PATHS=/tmp/gyresource-data
export TRIM_TEMP_LOGFILE=/tmp/gyresource-error.log
mkdir -p "$TRIM_APPDEST" "$TRIM_PKGVAR" "$TRIM_DATA_SHARE_PATHS"
cp -a /app/. "$TRIM_APPDEST/"
cp /fnos/configure_port.py "$TRIM_APPDEST/"
cp /fnos/main "$TRIM_APPDEST/main"
cp /app/web/content.json "$TRIM_DATA_SHARE_PATHS/"
printf '{"url":""}' > "$TRIM_DATA_SHARE_PATHS/source.json"
trap 'bash "$TRIM_APPDEST/main" stop || true' EXIT

for port in 6575 16575; do
  if [ "$port" != 6575 ]; then
    python "$TRIM_APPDEST/configure_port.py" --state "$TRIM_PKGVAR" --port "$port"
  fi
  for cycle in first-start restart; do
    bash "$TRIM_APPDEST/main" start
    bash "$TRIM_APPDEST/main" status
    python /fnos/check.py "$port"
    bash "$TRIM_APPDEST/main" stop
    test ! -S "$TRIM_APPDEST/app.sock"
    if bash "$TRIM_APPDEST/main" status; then echo "Stopped process still reported running"; exit 1; fi
  done
done
echo "fnOS lifecycle passed: empty TRIM_SERVICE_PORT, default/custom port, TCP, desktop gateway socket, stop/restart"
