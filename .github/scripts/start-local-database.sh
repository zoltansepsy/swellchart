#!/usr/bin/env bash
# Starts the local Supabase on a GitHub runner, for every CI job that needs it (issue #111).
# The arguments go to the Supabase CLI: `start-local-database.sh db start`.
set -euo pipefail

if [[ "${GITHUB_ACTIONS:-}" != "true" ]]; then
  echo "For GitHub runners only: it changes a kernel setting and deletes the local database." >&2
  exit 1
fi

# The ports of supabase/config.jsonc lie in Linux's ephemeral range (32768-60999), so an outgoing
# connection can hold one of them. Reserved, they are no longer handed out; binding them still works.
ports=54320-54329
reserved=$(sysctl -n net.ipv4.ip_local_reserved_ports)
sudo sysctl -w "net.ipv4.ip_local_reserved_ports=${reserved:+$reserved,}$ports"

# A connection opened before the reservation can still hold a port, hence the retries.
# TEMPORARY (proof for #111, reverted in the next commit): hold 54322 during the first attempt.
python3 -c 'import socket, time; s = socket.create_server(("0.0.0.0", 54322)); time.sleep(600)' &
dummy=$!
sleep 1

first_status=0
for attempt in 1 2 3; do
  if supabase "$@"; then
    exit 0
  else
    status=$?
  fi
  if ((first_status == 0)); then first_status=$status; fi

  echo "::warning::Attempt $attempt of 3 to start the local database failed (exit $status)."
  echo "Sockets on ports $ports:"
  sudo ss -tanp "sport >= :${ports%-*} and sport <= :${ports#*-}" || true

  kill "$dummy" 2>/dev/null || true # TEMPORARY

  if ((attempt < 3)); then
    supabase stop --no-backup || true
    sleep 5
  fi
done

echo "::error::The local database did not start in 3 attempts; the first error is above."
exit "$first_status"
