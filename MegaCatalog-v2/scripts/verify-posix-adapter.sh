#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
npx --yes node-gyp rebuild --directory=native
node scripts/smoke-posix-adapter.mjs
