#!/bin/sh
# Local Compose only. Demo mode and the demo seed refuse any database that is
# not on loopback, a deliberate guard against pointing fixtures at a real
# database. In Compose, Postgres and storage live in other containers, so this
# relays chosen loopback ports to them before starting the real command.
#
#   CASELOOP_LOOPBACK_RELAY="5432=postgres:5432,9090=s3mock:9090"
#
# Never set CASELOOP_LOOPBACK_RELAY in production; without it this script only
# runs the command.
set -e

relays=$(printf '%s' "${CASELOOP_LOOPBACK_RELAY:-}" | tr ',' ' ')
for relay in $relays; do
  port="${relay%%=*}"
  target="${relay#*=}"
  socat "TCP-LISTEN:${port},bind=127.0.0.1,fork,reuseaddr" "TCP:${target}" &
done
# Give the listeners a moment so the first database connection finds them.
[ -n "$relays" ] && sleep 1

exec "$@"
