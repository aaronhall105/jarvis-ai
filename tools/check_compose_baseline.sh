#!/usr/bin/env bash
# Read-only operator preflight, outside the pinned deployment payload.
set -euo pipefail
if [[ "$#" -ne 1 || -z "$1" || "$1" != /* ]]; then
  echo "Supply the absolute runtime directory." >&2
  exit 2
fi
LIVE_ROOT="$1"
verify_compose_baseline() {
  local service="$1" live planned
  live="$(docker inspect --format '{{index .Config.Labels "com.docker.compose.config-hash"}}' "$service")" || return 1
  planned="$(docker compose --project-name jarvis --project-directory "$LIVE_ROOT" \
    --file "$LIVE_ROOT/docker-compose.yml" --file "$LIVE_ROOT/docker-compose.override.yml" \
    config --hash "$service")" || return 1
  if [[ ! "$live" =~ ^[a-f0-9]{64}$ || "$planned" != "$service $live" ]]; then
    echo "Refusing $service replacement. Reconcile the live Compose layers before deployment." >&2
    return 1
  fi
}

verify_compose_baseline jarvis-core
verify_compose_baseline jarvis-speaker-verifier
echo "Both service hashes match the two-file configuration."
