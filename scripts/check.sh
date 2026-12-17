#!/usr/bin/env bash
# Run the checks CI's `build` job runs, stopping at the first failure.
#
#   scripts/check.sh            every area
#   scripts/check.sh --changed  only areas that differ from origin/main
#   scripts/check.sh client     named areas: client, engine, server
#   scripts/check.sh --fast ... typecheck and lint only, no tests (the pre-push hook runs --changed --fast)
#
# The `browser` job (cd client && pnpm e2e) is not included; run it for UI or data-flow changes.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# A git hook exports GIT_DIR and friends. Tests that run git in temp repos would
# then act on this repository (a `git init --bare` once made it bare).
while IFS= read -r name; do unset "$name"; done < <(env | sed -n 's/^\(GIT_[A-Z_]*\)=.*/\1/p')
"$ROOT_DIR/scripts/bootstrap.sh" >/dev/null

fast=
changed_only=
tests=", test"
pytest=", pytest"
args=()
for arg in "$@"; do
  case "$arg" in
    --fast) fast=1; tests=; pytest= ;;
    --changed) changed_only=1 ;;
    *) args+=("$arg") ;;
  esac
done
set -- "${args[@]-}"

areas=()
if [ -n "$changed_only" ]; then
  base="$(git -C "$ROOT_DIR" merge-base HEAD origin/main 2>/dev/null || echo origin/main)"
  changed="$(git -C "$ROOT_DIR" diff --name-only "$base" HEAD)"
  for area in client engine server; do
    if grep -q "^$area/" <<<"$changed"; then areas+=("$area"); fi
  done
  # The engine's contracts and Python helper are read by server and client tests.
  if [ -z "$fast" ] && grep -q "^engine/" <<<"$changed"; then
    for area in client server; do
      [[ " ${areas[*]-} " == *" $area "* ]] || areas+=("$area")
    done
  fi
elif [ -n "${1:-}" ]; then
  areas=("$@")
else
  areas=(client engine server)
fi

for area in "${areas[@]-}"; do
  case "$area" in
    client)
      echo "==> client: typecheck$tests"
      (cd "$ROOT_DIR/client" && pnpm -s typecheck && { [ -n "$fast" ] || pnpm -s test; })
      ;;
    engine)
      echo "==> engine: typecheck, lint$tests"
      (cd "$ROOT_DIR/engine" && pnpm -s typecheck && pnpm -s lint && { [ -n "$fast" ] || pnpm -s test; })
      ;;
    server)
      echo "==> server: ruff$pytest"
      (cd "$ROOT_DIR/server" && uv run --locked ruff check && { [ -n "$fast" ] || uv run --locked pytest -q; })
      ;;
    "") ;;
    *)
      echo "unknown area: $area (client, engine, server)" >&2
      exit 2
      ;;
  esac
done
echo "==> checks passed: ${areas[*]-none}"
