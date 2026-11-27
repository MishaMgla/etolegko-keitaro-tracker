#!/usr/bin/env bash
# Сводка: статус принятия в ветке main и последний результат исполнителя по каждой задаче.
set -euo pipefail
ROOT="$(git rev-parse --show-toplevel)"; cd "$ROOT"; TM="scripts/ralph/taskmeta.py"
printf '%-8s %-12s %s\n' "ID" "MAIN" "ПОСЛЕДНИЙ ЗАПУСК"
git ls-tree --name-only main docs/tasks/ | grep -E '/W[0-9]-[0-9]+-' | while read -r f; do
  id="$(basename "$f" | cut -d- -f1,2)"; st="$(python3 -I "$TM" status "$f" --rev main 2>/dev/null || echo '?')"
  last="$(ls -1t .ralph/runs/*/"$id".json 2>/dev/null | head -1 || true)"
  run="-"; [[ -n "$last" ]] && run="$(python3 -I -c '
import json,sys
try:
    d=json.load(open(sys.argv[1])); print(d.get("result","?"), d.get("reason",""))
except Exception as e:
    print("повреждён:", e)' "$last")"
  printf '%-8s %-12s %s\n' "$id" "$st" "$run"
done
