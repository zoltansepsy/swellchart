#!/bin/sh
# Runs a command in the Playwright image that CI uses, so screenshots match CI pixel for pixel.
#   sh scripts/playwright-docker.sh node scripts/make-icons.mjs
set -eu
cd "$(dirname "$0")/.."
web=$(pwd)
version=$(node -p "require('./package.json').devDependencies['@playwright/test']")
store=$(corepack pnpm store path 2>/dev/null || true)
mounts="-v $web:$web"
# pnpm links packages from its store by absolute path; mount it read-only at the same path.
if [ -n "$store" ] && [ -d "$store" ]; then mounts="$mounts -v $store:$store:ro"; fi
# Files must end up owned by you. With normal Docker, run as your user. With rootless Docker,
# root inside the container already is you on the host, and any other user would be a stranger.
user="--user $(id -u):$(id -g)"
if docker info --format '{{.SecurityOptions}}' 2>/dev/null | grep -q rootless; then user=""; fi
# shellcheck disable=SC2086
exec docker run --rm --init --ipc=host $user -e HOME=/tmp $mounts -w "$web" \
  "mcr.microsoft.com/playwright:v$version-noble" "$@"
