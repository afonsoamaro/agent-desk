#!/bin/bash
# Render every mock frame of the built-in views in the three locales, for the FN-24 golden
# comparison: run it with the executable of `main` and of the branch on the same machine, then
# `diff -r` the two directories. Font metrics differ between machines, so the PNGs are not kept.
# Usage: golden.sh <agent-desk executable> <output dir>
set -euo pipefail
for loc in en pt-BR es; do
  for view in approval usage system; do
    AGENT_DESK_LOCALE="$loc" "$1" preview "$view" --out "$2/$loc/$view" >/dev/null
  done
done
