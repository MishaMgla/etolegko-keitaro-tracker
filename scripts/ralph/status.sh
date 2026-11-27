#!/usr/bin/env bash
# Сводка статусов задач: main и активные worktree.
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel)"; WT_BASE="$(dirname "$ROOT")/$(basename "$ROOT")-wt"
printf '%-8s %-12s %s\n' "ID" "СТАТУС" "ГДЕ"
for f in "$ROOT"/docs/tasks/W*-*.md; do
  id="$(basename "$f" | cut -d- -f1,2)"; src="main"; file="$f"
  if [[ -f "$WT_BASE/$id/docs/tasks/$(basename "$f")" ]]; then file="$WT_BASE/$id/docs/tasks/$(basename "$f")"; src="worktree"; fi
  st="$(grep -oE '^\| Статус \| [a-z_]+ \|$' "$file" | awk '{print $4}')"
  printf '%-8s %-12s %s\n' "$id" "${st:-?}" "$src"
done
